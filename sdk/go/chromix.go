// Package chromix starts a local Chromix browser in a visible window, reads the
// address and title of its tabs, and closes them. The pages themselves are left
// to the person at the screen: nothing is injected and no script runs.
//
//	browser, page, err := chromix.Launch(ctx, chromix.Options{Browser: `D:\chromix`}, "https://example.com")
//	if err != nil {
//		return err
//	}
//	defer browser.Close(ctx)
//	info, err := page.WaitFor(ctx, func(i chromix.Info) bool { return i.Title != "" })
//
// A service running inside WSL can start the Windows browser. It cannot reach
// the Windows loopback address, so there the requests go through curl.exe.
//
// Chrome, Chromium and Edge work too, except for proxies with a password.
package chromix

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
)

var (
	// ErrClosed means the tab or the whole browser is gone.
	ErrClosed = errors.New("chromix: the browser window is closed")
	// ErrNotFound means Options.Browser does not lead to a browser program.
	ErrNotFound = errors.New("chromix: browser program not found")
	// ErrPath means a path this process cannot use, such as a network share.
	ErrPath = errors.New("chromix: unusable path")
	// ErrProxy means Options.Proxy is malformed or not supported.
	ErrProxy = errors.New("chromix: unusable proxy")
	// ErrExited means the browser quit before it showed a page.
	ErrExited = errors.New("chromix: the browser exited right after starting")
)

// Options configures Launch.
type Options struct {
	// Browser is the folder the Chromix archive was extracted to, or the path of
	// the program. Inside WSL it may be a Windows path.
	Browser string
	// DataDir keeps cookies and logins between launches. Empty uses a temporary
	// folder, removed when the browser exits while this process still runs.
	DataDir string
	// Proxy is host:port or a URL with scheme http, https, socks4, socks5 or
	// socks5h. Only SOCKS5 takes user:password@, and only Chromix supports it.
	Proxy string
	// TrustedSPKI lists base64 SHA-256 hashes of public keys, separated by
	// commas, whose certificates are accepted despite errors.
	TrustedSPKI string
}

var (
	launching sync.Map // data folder -> chan struct{}, held during a launch
	started   sync.Map // endpoint -> process, for browsers this process started
)

type process struct {
	handle *os.Process
	exited <-chan struct{}
}

// Launch starts the browser and opens target, an http or https address. When a
// browser already runs on DataDir, target opens as a new tab there instead, and
// that browser keeps the proxy and certificates it was started with.
//
// ctx bounds only the launch; ending it later does not close the browser.
func Launch(ctx context.Context, o Options, target string) (*Browser, *Page, error) {
	if err := checkTarget(target); err != nil {
		return nil, nil, err
	}
	program, windows, err := findProgram(o.Browser)
	if err != nil {
		return nil, nil, err
	}
	proxy, credentials, err := parseProxy(o.Proxy)
	if err != nil {
		return nil, nil, err
	}
	if credentials != "" && !isChromix(program) {
		return nil, nil, fmt.Errorf("%w: only Chromix supports a SOCKS5 password", ErrProxy)
	}
	prefix := nativePrefix
	if windows && filepath.Separator == '/' {
		prefix = windowsPrefix
	}

	temporary := strings.TrimSpace(o.DataDir) == ""
	var profile string
	if temporary {
		if profile, err = temporaryProfile(prefix); err != nil {
			return nil, nil, err
		}
	} else {
		if profile, err = localPath(o.DataDir); err != nil {
			return nil, nil, fmt.Errorf("data folder: %w", err)
		}
		// A second launch on the same folder has to see the first one's browser.
		lock, _ := launching.LoadOrStore(profile, make(chan struct{}, 1))
		select {
		case lock.(chan struct{}) <- struct{}{}:
			defer func() { <-lock.(chan struct{}) }()
		case <-ctx.Done():
			return nil, nil, ctx.Err()
		}
		if err := os.MkdirAll(profile, 0o700); err != nil {
			return nil, nil, fmt.Errorf("chromix: create the data folder: %w", err)
		}
		if browser := running(ctx, profile, prefix); browser != nil {
			page, err := browser.Open(ctx, target)
			if err == nil {
				return browser, page, nil
			}
			if !errors.Is(err, ErrClosed) {
				return nil, nil, err
			}
		}
		// Left by an earlier run; it would be taken for the new browser's.
		if err := os.Remove(filepath.Join(profile, portFile)); err != nil && !errors.Is(err, os.ErrNotExist) {
			return nil, nil, fmt.Errorf("chromix: the data folder is in use: %w", err)
		}
	}

	discard := func() {
		if temporary {
			_ = os.RemoveAll(profile)
		}
	}
	dataArg := profile
	if prefix == windowsPrefix {
		if dataArg, err = windowsPath(profile); err != nil {
			discard()
			return nil, nil, err
		}
	}
	args := []string{"--remote-debugging-port=0", "--user-data-dir=" + dataArg,
		"--no-first-run", "--no-default-browser-check", "--new-window"}
	if proxy != "" {
		// As in the Python and Node SDKs: WebRTC must not go around the proxy.
		args = append(args, "--proxy-server="+proxy,
			"--force-webrtc-ip-handling-policy=disable_non_proxied_udp")
	}
	if o.TrustedSPKI != "" {
		args = append(args, "--ignore-certificate-errors-spki-list="+o.TrustedSPKI)
	}
	cmd := exec.Command(program, append(args, target)...)
	cmd.Env = launchEnv(os.Environ(), credentials)
	if err := cmd.Start(); err != nil {
		discard()
		return nil, nil, fmt.Errorf("chromix: start the browser: %w", err)
	}
	exited := make(chan struct{})
	mine := &process{handle: cmd.Process, exited: exited}
	go func() {
		_ = cmd.Wait()
		close(exited)
		started.Range(func(endpoint, p any) bool {
			if p == any(mine) {
				started.Delete(endpoint)
			}
			return true
		})
		if temporary {
			removeProfile(profile)
		}
	}()

	tick := time.NewTicker(200 * time.Millisecond)
	defer tick.Stop()
	for {
		if browser := running(ctx, profile, prefix); browser != nil {
			started.Store(browser.endpoint, mine)
			if page := browser.firstPage(ctx, target); page != nil {
				return browser, page, nil
			}
		}
		select {
		case <-exited:
			if temporary {
				return nil, nil, fmt.Errorf("%w: it needs a desktop, and on Linux a user other than root", ErrExited)
			}
			return nil, nil, fmt.Errorf("%w: another browser may be using the data folder", ErrExited)
		case <-ctx.Done():
			// Killing the process does not reach a Windows browser from inside WSL,
			// so close its tabs first.
			closing, cancel := context.WithTimeout(context.WithoutCancel(ctx), 10*time.Second)
			if browser := running(closing, profile, prefix); browser != nil {
				_ = browser.Close(closing)
			}
			cancel()
			_ = cmd.Process.Kill()
			return nil, nil, fmt.Errorf("chromix: the browser started but showed no page: %w", ctx.Err())
		case <-tick.C:
		}
	}
}

// checkTarget also keeps a target from being read as a browser switch.
func checkTarget(target string) error {
	u, err := url.Parse(target)
	if err != nil || (u.Scheme != "http" && u.Scheme != "https") || u.Host == "" {
		// The address may hold a token, so it is not repeated.
		return errors.New("chromix: the address must start with http:// or https://")
	}
	return nil
}

// running returns the browser that owns profile, or nil. The port in a file left
// behind may belong to another browser by now, so the browser's ID is compared.
func running(ctx context.Context, profile, prefix string) *Browser {
	raw, err := os.ReadFile(filepath.Join(profile, portFile))
	if err != nil {
		return nil
	}
	first, rest, _ := strings.Cut(string(raw), "\n")
	port, err := strconv.Atoi(strings.TrimSpace(first))
	path := strings.TrimSpace(rest)
	if err != nil || port < 1 || port > 65535 || path == "" {
		return nil
	}
	browser := Connect(prefix + strconv.Itoa(port))
	version, err := browser.version(ctx)
	if err != nil || !strings.HasSuffix(version.WebSocket, path) {
		return nil
	}
	return browser
}

// firstPage finds the tab Launch opened. The site may have redirected it already.
func (b *Browser) firstPage(ctx context.Context, target string) *Page {
	pages, err := b.Pages(ctx)
	if err != nil {
		return nil
	}
	want, _ := url.Parse(target)
	var other *Page
	for _, page := range pages {
		if u, err := url.Parse(page.URL); err == nil && u.Host == want.Host {
			return b.Page(page.ID)
		}
		if other == nil && strings.HasPrefix(page.URL, "http") {
			other = b.Page(page.ID)
		}
	}
	return other
}

// removeProfile retries: child processes hold files a little longer than the browser.
func removeProfile(dir string) {
	for range 10 {
		if os.RemoveAll(dir) == nil {
			return
		}
		time.Sleep(time.Second)
	}
}

// launchEnv drops inherited credentials and adds this launch's. Windows programs
// started from WSL only receive variables named in WSLENV.
func launchEnv(parent []string, credentials string) []string {
	env, wslenv := []string{}, ""
	for _, entry := range parent {
		name, value, _ := strings.Cut(entry, "=")
		switch strings.ToUpper(name) {
		case socksAuthEnv:
		case "WSLENV":
			wslenv = value
		default:
			env = append(env, entry)
		}
	}
	if credentials != "" {
		env = append(env, socksAuthEnv+"="+credentials)
		wslenv = strings.Trim(wslenv+":"+socksAuthEnv+"/w", ":")
	}
	if wslenv != "" {
		env = append(env, "WSLENV="+wslenv)
	}
	return env
}

type versionInfo struct {
	Browser   string `json:"Browser"`
	WebSocket string `json:"webSocketDebuggerUrl"`
}

func (b *Browser) version(ctx context.Context) (versionInfo, error) {
	var v versionInfo
	raw, err := call(ctx, b.endpoint, "GET", "/json/version")
	if err != nil {
		return v, err
	}
	return v, json.Unmarshal(raw, &v)
}
