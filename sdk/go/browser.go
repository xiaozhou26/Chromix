package chromix

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"html"
	"io"
	"net/http"
	"net/url"
	"os"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"syscall"
	"time"
)

const (
	nativePrefix  = "local:"     // a browser on this system
	windowsPrefix = "local-win:" // a Windows browser started from WSL
	portFile      = "DevToolsActivePort"
)

// Browser is a running browser.
type Browser struct{ endpoint string }

// Page is one tab.
type Page struct {
	browser *Browser
	id      string
}

// Info is what a tab shows at one moment.
type Info struct{ ID, URL, Title string }

// Connect returns the browser Endpoint described. It sends nothing; calls return
// ErrClosed once that browser has exited.
func Connect(endpoint string) *Browser { return &Browser{endpoint: endpoint} }

// IsEndpoint reports whether s has the form Endpoint returns.
func IsEndpoint(s string) bool {
	_, _, err := parseEndpoint(s)
	return err == nil
}

// Endpoint is a string to store and pass to Connect later. It is only valid
// until the browser exits; afterwards another browser may get the same port.
func (b *Browser) Endpoint() string { return b.endpoint }

// Page returns the tab with that ID. It sends nothing.
func (b *Browser) Page(id string) *Page { return &Page{browser: b, id: id} }

// Open opens target, an http or https address, in a new tab.
func (b *Browser) Open(ctx context.Context, target string) (*Page, error) {
	if err := checkTarget(target); err != nil {
		return nil, err
	}
	// The whole address is escaped, or everything after its first & is lost.
	raw, err := call(ctx, b.endpoint, http.MethodPut, "/json/new?"+url.QueryEscape(target))
	if err != nil {
		return nil, err
	}
	var t tab
	if err := json.Unmarshal(raw, &t); err != nil || t.ID == "" {
		return nil, errors.New("chromix: the browser returned no new tab")
	}
	return b.Page(t.ID), nil
}

type tab struct {
	ID    string `json:"id"`
	Type  string `json:"type"`
	URL   string `json:"url"`
	Title string `json:"title"`
}

// Pages lists the open tabs.
func (b *Browser) Pages(ctx context.Context) ([]Info, error) {
	raw, err := call(ctx, b.endpoint, http.MethodGet, "/json/list")
	if err != nil {
		return nil, err
	}
	var tabs []tab
	if err := json.Unmarshal(raw, &tabs); err != nil {
		return nil, fmt.Errorf("chromix: read the tab list: %w", err)
	}
	pages := []Info{}
	for _, t := range tabs {
		if t.Type == "page" {
			// Chromium escapes titles for HTML here.
			pages = append(pages, Info{ID: t.ID, URL: t.URL, Title: html.UnescapeString(t.Title)})
		}
	}
	return pages, nil
}

// Version returns the product and version, such as Chrome/157.0.8103.78.
func (b *Browser) Version(ctx context.Context) (string, error) {
	v, err := b.version(ctx)
	return v.Browser, err
}

// Close closes every tab, which ends the browser on Windows and Linux. On macOS
// Chromium stays open without a window, so a browser this process started is
// also told to quit. Close waits up to five seconds for such a browser to exit.
// A browser that has already exited is not an error.
func (b *Browser) Close(ctx context.Context) error {
	pages, err := b.Pages(ctx)
	if errors.Is(err, ErrClosed) {
		return nil
	}
	for _, page := range pages {
		err = errors.Join(err, b.Page(page.ID).Close(ctx))
	}
	if p, ok := started.Load(b.endpoint); ok {
		p.(*process).end(ctx)
	}
	return err
}

// end waits for the browser to exit by itself, then asks it to.
func (p *process) end(ctx context.Context) {
	patience := 3 * time.Second
	if runtime.GOOS == "darwin" {
		patience = 500 * time.Millisecond
	}
	for _, wait := range []time.Duration{patience, 2 * time.Second} {
		select {
		case <-p.exited:
			return
		case <-ctx.Done():
			return
		case <-time.After(wait):
			// A signal does not reach a Windows browser; there the last tab ends it.
			_ = p.handle.Signal(syscall.SIGTERM)
		}
	}
}

// ID identifies the tab. Store it with Endpoint to find the tab again.
func (p *Page) ID() string { return p.id }

// Browser returns the browser the tab belongs to.
func (p *Page) Browser() *Browser { return p.browser }

// Info reads the tab's address and title, or returns ErrClosed if it is gone.
func (p *Page) Info(ctx context.Context) (Info, error) {
	pages, err := p.browser.Pages(ctx)
	if err != nil {
		return Info{}, err
	}
	for _, info := range pages {
		if info.ID == p.id {
			return info, nil
		}
	}
	return Info{}, ErrClosed
}

// WaitFor reads the tab every second until ok returns true, the tab is closed
// or ctx ends.
func (p *Page) WaitFor(ctx context.Context, ok func(Info) bool) (Info, error) {
	tick := time.NewTicker(time.Second)
	defer tick.Stop()
	for {
		info, err := p.Info(ctx)
		if errors.Is(err, ErrClosed) || (err == nil && ok(info)) {
			return info, err
		}
		select {
		case <-ctx.Done():
			return info, ctx.Err()
		case <-tick.C:
		}
	}
}

// Activate brings the tab to the front.
func (p *Page) Activate(ctx context.Context) error {
	return p.act(ctx, "activate")
}

// Close closes the tab; the browser exits with its last one. A tab that is
// already closed is not an error.
func (p *Page) Close(ctx context.Context) error {
	if err := p.act(ctx, "close"); !errors.Is(err, ErrClosed) {
		return err
	}
	return nil
}

func (p *Page) act(ctx context.Context, action string) error {
	_, err := call(ctx, p.browser.endpoint, http.MethodGet, "/json/"+action+"/"+url.PathEscape(p.id))
	if errors.Is(err, errNoTarget) {
		return ErrClosed
	}
	return err
}

func parseEndpoint(s string) (windows bool, port int, err error) {
	number, windows := strings.CutPrefix(s, windowsPrefix)
	if !windows {
		var native bool
		if number, native = strings.CutPrefix(s, nativePrefix); !native {
			return false, 0, errors.New("chromix: not a browser endpoint")
		}
	}
	port, err = strconv.Atoi(number)
	if err != nil || port < 1 || port > 65535 {
		return false, 0, errors.New("chromix: not a browser endpoint")
	}
	return windows, port, nil
}

// errNoTarget is a 404: the browser runs but has no tab with that ID.
var errNoTarget = errors.New("chromix: no such tab")

var direct = &http.Client{
	Transport: &http.Transport{DisableKeepAlives: true}, // Proxy stays nil: loopback only
	Timeout:   5 * time.Second,
}

// call asks the browser's loopback port. Errors never carry the path, which may
// hold the address of a page.
func call(ctx context.Context, endpoint, method, path string) ([]byte, error) {
	windows, port, err := parseEndpoint(endpoint)
	if err != nil {
		return nil, err
	}
	address := "http://127.0.0.1:" + strconv.Itoa(port) + path
	if windows {
		return callWindows(ctx, method, address)
	}
	request, err := http.NewRequestWithContext(ctx, method, address, nil)
	if err != nil {
		return nil, errors.New("chromix: invalid request")
	}
	response, err := direct.Do(request)
	if err != nil {
		switch {
		case ctx.Err() != nil:
			return nil, ctx.Err()
		case os.IsTimeout(err):
			return nil, errors.New("chromix: the browser did not answer in time")
		}
		return nil, ErrClosed
	}
	defer response.Body.Close()
	if response.StatusCode == http.StatusNotFound {
		return nil, errNoTarget
	}
	if response.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("chromix: the browser answered HTTP %d", response.StatusCode)
	}
	return io.ReadAll(io.LimitReader(response.Body, 4<<20))
}

// callWindows uses the curl.exe that Windows ships. The status code is appended
// to the body, since curl's own message for it would repeat the address.
func callWindows(ctx context.Context, method, address string) ([]byte, error) {
	out, err := exec.CommandContext(ctx, windowsTool("curl.exe"), "-s", "-g", "-m", "5",
		"--noproxy", "*", "-w", "%{http_code}", "-X", method, address).Output()
	if ctx.Err() != nil {
		return nil, ctx.Err()
	}
	if err != nil {
		var exit *exec.ExitError
		if !errors.As(err, &exit) {
			return nil, fmt.Errorf("chromix: run the Windows curl.exe: %w", err)
		}
		switch exit.ExitCode() {
		case 7, 52, 56: // refused, or closed while answering
			return nil, ErrClosed
		case 28:
			return nil, errors.New("chromix: the browser did not answer in time")
		}
		return nil, fmt.Errorf("chromix: the Windows curl.exe failed with code %d", exit.ExitCode())
	}
	if len(out) < 3 {
		return nil, errors.New("chromix: the browser gave no answer")
	}
	body, status := out[:len(out)-3], string(out[len(out)-3:])
	switch status {
	case "200":
		return body, nil
	case "404":
		return nil, errNoTarget
	}
	return nil, fmt.Errorf("chromix: the browser answered HTTP %s", status)
}
