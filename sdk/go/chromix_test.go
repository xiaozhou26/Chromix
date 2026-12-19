package chromix

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"
)

// fakeBrowser puts a script named chrome into a folder. It records its arguments
// and serves the endpoints of a browser until the test ends.
func fakeBrowser(t *testing.T) (dir string, launches func() string) {
	t.Helper()
	if runtime.GOOS == "windows" {
		t.Skip("the fake browser is a shell script")
	}
	dir = t.TempDir()
	var mu sync.Mutex
	tabs := map[string]string{"T1": "https://bank.example/3ds?a=1&b=2"}
	var server *httptest.Server
	server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		defer mu.Unlock()
		id := r.URL.Path[strings.LastIndex(r.URL.Path, "/")+1:]
		switch {
		case r.URL.Path == "/json/version":
			fmt.Fprintf(w, `{"Browser":"Chrome/159.0.8154.58","webSocketDebuggerUrl":"ws://%s/devtools/browser/abc"}`, r.Host)
		case r.URL.Path == "/json/list":
			list := []map[string]string{{"id": "EXT", "type": "background_page", "url": "chrome-extension://x"}}
			for id, u := range tabs {
				list = append(list, map[string]string{"id": id, "type": "page", "url": u, "title": "Tom &amp; Jerry"})
			}
			_ = json.NewEncoder(w).Encode(list)
		case r.URL.Path == "/json/new" && r.Method == http.MethodPut:
			u, _ := url.QueryUnescape(r.URL.RawQuery)
			id := fmt.Sprintf("T%d", len(tabs)+1)
			tabs[id] = u
			_ = json.NewEncoder(w).Encode(map[string]string{"id": id, "type": "page", "url": u})
		case tabs[id] != "" && strings.HasPrefix(r.URL.Path, "/json/close/"):
			delete(tabs, id)
			fmt.Fprint(w, "Target is closing")
		case tabs[id] != "" && strings.HasPrefix(r.URL.Path, "/json/activate/"):
			fmt.Fprint(w, "Target activated")
		default:
			http.NotFound(w, r)
		}
	}))
	quit := filepath.Join(dir, "quit")
	t.Cleanup(func() {
		_ = os.WriteFile(quit, nil, 0o600)
		server.Close()
		time.Sleep(150 * time.Millisecond)
	})
	script := fmt.Sprintf(`#!/bin/sh
echo "$*" >> '%s/args'
for a in "$@"; do case "$a" in --user-data-dir=*) d="${a#--user-data-dir=}";; esac; done
printf '%s\n/devtools/browser/abc' > "$d/DevToolsActivePort"
while [ ! -f '%s' ]; do sleep 0.05; done
`, dir, server.URL[strings.LastIndex(server.URL, ":")+1:], quit)
	writeFile(t, filepath.Join(dir, "chrome"), script)
	return dir, func() string { raw, _ := os.ReadFile(filepath.Join(dir, "args")); return string(raw) }
}

func writeFile(t *testing.T, path, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o700); err != nil {
		t.Fatal(err)
	}
}

func testContext(t *testing.T) context.Context {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	t.Cleanup(cancel)
	return ctx
}

func TestLaunchReadAndClose(t *testing.T) {
	dir, launches := fakeBrowser(t)
	ctx := testContext(t)
	data := filepath.Join(t.TempDir(), "profile")
	o := Options{Browser: dir, DataDir: data, Proxy: "127.0.0.1:7890", TrustedSPKI: "abc="}
	first := "https://bank.example/3ds?a=1&b=2"
	b, p, err := Launch(ctx, o, first)
	if err != nil {
		t.Fatal(err)
	}
	if !IsEndpoint(b.Endpoint()) || p.ID() != "T1" || p.Browser() != b {
		t.Fatalf("endpoint %q, page %q", b.Endpoint(), p.ID())
	}
	for _, want := range []string{"--user-data-dir=" + data, "--proxy-server=http://127.0.0.1:7890",
		"disable_non_proxied_udp", "--ignore-certificate-errors-spki-list=abc=", first} {
		if !strings.Contains(launches(), want) {
			t.Errorf("missing %s in %s", want, launches())
		}
	}
	if v, err := b.Version(ctx); err != nil || v != "Chrome/159.0.8154.58" {
		t.Errorf("Version = %q, %v", v, err)
	}

	// The same folder again: a new tab in the same browser, with its whole address.
	second := "https://bank.example/next?x=1&y=%2F"
	b2, p2, err := Launch(ctx, o, second)
	if err != nil {
		t.Fatal(err)
	}
	if n := strings.Count(launches(), "--user-data-dir="); n != 1 || b2.Endpoint() != b.Endpoint() {
		t.Errorf("%d browsers started, want 1", n)
	}
	info, err := p2.WaitFor(ctx, func(i Info) bool { return i.Title != "" })
	if err != nil || info.URL != second || info.Title != "Tom & Jerry" {
		t.Errorf("new tab %+v, %v", info, err)
	}
	if err := p2.Activate(ctx); err != nil {
		t.Error(err)
	}

	again := Connect(b.Endpoint()).Page(p.ID())
	if info, err := again.Info(ctx); err != nil || info.URL != first {
		t.Errorf("found again: %+v, %v", info, err)
	}
	for range 2 { // closing twice is fine
		if err := again.Close(ctx); err != nil {
			t.Error(err)
		}
	}
	if _, err := p.WaitFor(ctx, func(Info) bool { return true }); !errors.Is(err, ErrClosed) {
		t.Errorf("WaitFor on a closed tab: %v", err)
	}
	if err := p.Activate(ctx); !errors.Is(err, ErrClosed) {
		t.Errorf("Activate on a closed tab: %v", err)
	}
	if err := b.Close(ctx); err != nil {
		t.Error(err)
	}
	if pages, err := b.Pages(ctx); err != nil || len(pages) != 0 {
		t.Errorf("pages after Close: %v, %v", pages, err)
	}
	// The script outlives its tabs, as Chromium does on macOS.
	if _, running := started.Load(b.Endpoint()); running {
		t.Error("the browser is still running after Close")
	}
}

func TestBrowserThatExited(t *testing.T) {
	ctx := testContext(t)
	server := httptest.NewServer(http.NotFoundHandler())
	port := server.URL[strings.LastIndex(server.URL, ":")+1:]
	server.Close()
	gone := Connect("local:" + port)
	if _, err := gone.Page("x").Info(ctx); !errors.Is(err, ErrClosed) {
		t.Errorf("Info: %v", err)
	}
	if _, err := gone.Open(ctx, "https://a.example/?token=secret"); !errors.Is(err, ErrClosed) {
		t.Errorf("Open: %v", err)
	}
	if err := gone.Close(ctx); err != nil {
		t.Errorf("Close: %v", err)
	}
}

// A port file left behind can name a port that another browser has by now.
func TestStalePortFileIsNotTrusted(t *testing.T) {
	dir, launches := fakeBrowser(t)
	ctx := testContext(t)
	other := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/json/version" {
			t.Errorf("request %s went to the other browser", r.URL.Path)
		}
		fmt.Fprint(w, `{"webSocketDebuggerUrl":"ws://x/devtools/browser/other"}`)
	}))
	defer other.Close()
	data := t.TempDir()
	writeFile(t, filepath.Join(data, portFile), other.URL[strings.LastIndex(other.URL, ":")+1:]+"\n/devtools/browser/old")
	b, _, err := Launch(ctx, Options{Browser: dir, DataDir: data}, "https://bank.example/")
	if err != nil || strings.Contains(other.URL, strings.TrimPrefix(b.Endpoint(), nativePrefix)) {
		t.Fatalf("%v, %v", b, err)
	}
	if strings.Count(launches(), "--user-data-dir=") != 1 {
		t.Error("no new browser was started")
	}
}

func TestTemporaryFolderIsRemoved(t *testing.T) {
	dir, launches := fakeBrowser(t)
	if _, _, err := Launch(testContext(t), Options{Browser: dir}, "https://bank.example/"); err != nil {
		t.Fatal(err)
	}
	_, rest, _ := strings.Cut(launches(), "--user-data-dir=")
	profile, _, _ := strings.Cut(rest, " ")
	if _, err := os.Stat(profile); err != nil {
		t.Fatal(err)
	}
	writeFile(t, filepath.Join(dir, "quit"), "")
	for range 50 {
		if _, err := os.Stat(profile); errors.Is(err, os.ErrNotExist) {
			return
		}
		time.Sleep(100 * time.Millisecond)
	}
	t.Error("the temporary data folder is still there")
}

func TestLaunchReportsImmediateExit(t *testing.T) {
	dir, _ := fakeBrowser(t)
	writeFile(t, filepath.Join(dir, "chrome"), "#!/bin/sh\nexit 0\n")
	if _, _, err := Launch(testContext(t), Options{Browser: dir}, "https://bank.example/"); !errors.Is(err, ErrExited) {
		t.Fatalf("err = %v", err)
	}
}

func TestLaunchStopsWithItsContext(t *testing.T) {
	dir, launches := fakeBrowser(t)
	writeFile(t, filepath.Join(dir, "chrome"), fmt.Sprintf("#!/bin/sh\necho \"$*\" > '%s/args'\nexec sleep 30\n", dir))
	ctx, cancel := context.WithTimeout(context.Background(), 500*time.Millisecond)
	defer cancel()
	if _, _, err := Launch(ctx, Options{Browser: dir}, "https://bank.example/"); !errors.Is(err, context.DeadlineExceeded) {
		t.Fatalf("err = %v", err)
	}
	// Its folder goes only after the process has ended.
	_, rest, _ := strings.Cut(launches(), "--user-data-dir=")
	profile, _, _ := strings.Cut(rest, " ")
	for range 50 {
		if _, err := os.Stat(profile); errors.Is(err, os.ErrNotExist) {
			return
		}
		time.Sleep(100 * time.Millisecond)
	}
	t.Error("the browser was left running")
}

func TestTargetsAreWebAddresses(t *testing.T) {
	for _, bad := range []string{"", "--no-sandbox", "file:///etc/passwd", "javascript:alert(1)", "bank.example?token=secret"} {
		_, _, err := Launch(context.Background(), Options{Browser: "/missing"}, bad)
		if err == nil || errors.Is(err, ErrNotFound) || strings.Contains(err.Error(), "secret") {
			t.Errorf("Launch(%q) = %v", bad, err)
		}
		if _, err := Connect("local:1").Open(context.Background(), bad); err == nil || errors.Is(err, ErrClosed) {
			t.Errorf("Open(%q) = %v", bad, err)
		}
	}
}

func TestEndpoints(t *testing.T) {
	for _, good := range []string{"local:1", "local-win:65535"} {
		if !IsEndpoint(good) {
			t.Errorf("IsEndpoint(%q) = false", good)
		}
	}
	for _, bad := range []string{"", "local:", "local:0", "local:65536", "local:80/x", "http://127.0.0.1:80", "local:80@evil.example"} {
		if IsEndpoint(bad) {
			t.Errorf("IsEndpoint(%q) = true", bad)
		}
		if _, err := Connect(bad).Pages(context.Background()); err == nil {
			t.Errorf("Pages on %q succeeded", bad)
		}
	}
}

func TestParseProxy(t *testing.T) {
	for raw, want := range map[string][2]string{
		"":                                {"", ""},
		"1.2.3.4:80":                      {"http://1.2.3.4:80", ""},
		"socks5h://1.2.3.4:108":           {"socks5://1.2.3.4:108", ""},
		"socks5://u:p%40s@H.Example:1081": {"socks5://h.example:1081", `{"host":"h.example","password":"p@s","port":1081,"username":"u","version":1}`},
		"socks5://u:p@[::1]":              {"socks5://[::1]", `{"host":"::1","password":"p","port":1080,"username":"u","version":1}`},
	} {
		if server, auth, err := parseProxy(raw); err != nil || server != want[0] || auth != want[1] {
			t.Errorf("parseProxy(%q) = %q, %q, %v", raw, server, auth, err)
		}
	}
	for _, bad := range []string{"user:secret@1.2.3.4:80", "http://user:secret@h:80", "socks5://user@h:80", "ftp://h:1",
		"://", "h:0", "h:99999", "socks5://user:secret@h:80/path", "socks5://user:sec%zzret@h:80", "http=h:80;https=h:81"} {
		if _, _, err := parseProxy(bad); !errors.Is(err, ErrProxy) || strings.Contains(err.Error(), "sec") {
			t.Errorf("parseProxy(%q) err = %v", bad, err)
		}
	}
}

func TestCredentialsStayOffTheCommandLine(t *testing.T) {
	dir, launches := fakeBrowser(t)
	ctx := testContext(t)
	o := Options{Browser: dir, Proxy: "socks5://user:secret@127.0.0.1:1080"}
	if _, _, err := Launch(ctx, o, "https://bank.example/"); !errors.Is(err, ErrProxy) {
		t.Fatalf("stock Chrome: %v", err)
	}
	writeFile(t, filepath.Join(dir, "LICENSE.chromix"), "")
	if _, _, err := Launch(ctx, o, "https://bank.example/"); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(launches(), "--proxy-server=socks5://127.0.0.1:1080") || strings.Contains(launches(), "secret") {
		t.Errorf("arguments: %s", launches())
	}
	got := launchEnv([]string{"A=1", "chromix_socks5_auth=old", "WSLENV=X/p"}, "new")
	if want := []string{"A=1", "CHROMIX_SOCKS5_AUTH=new", "WSLENV=X/p:CHROMIX_SOCKS5_AUTH/w"}; !reflect.DeepEqual(got, want) {
		t.Errorf("environment: %q", got)
	}
	if got := launchEnv([]string{"CHROMIX_SOCKS5_AUTH=old"}, ""); len(got) != 0 {
		t.Errorf("inherited credentials kept: %q", got)
	}
}

func TestProgram(t *testing.T) {
	for _, name := range []string{"chrome", "chrome.exe", "chromix/chrome.exe", "Chromium.app/Contents/MacOS/Chromium"} {
		dir := t.TempDir()
		want := filepath.Join(dir, filepath.FromSlash(name))
		writeFile(t, want, "")
		if got, err := Program(dir); err != nil || got != want {
			t.Errorf("Program for %s = %q, %v", name, got, err)
		}
		if got, err := Program(want); err != nil || got != want {
			t.Errorf("Program for the file %s = %q, %v", name, got, err)
		}
		if isChromix(want) {
			t.Errorf("%s was taken for Chromix", name)
		}
	}
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, "LICENSE.chromix"), "")
	if !isChromix(filepath.Join(dir, "chrome")) || !isChromix(filepath.Join(dir, "Chromium.app/Contents/MacOS/Chromium")) {
		t.Error("a Chromix folder was not recognised")
	}
	other := filepath.Join(dir, "sh")
	writeFile(t, other, "")
	for _, bad := range []string{"", t.TempDir(), filepath.Join(dir, "missing"), other} {
		if got, err := Program(bad); !errors.Is(err, ErrNotFound) {
			t.Errorf("Program(%q) = %q, %v", bad, got, err)
		}
	}
	for _, bad := range []string{"chrome", `\\nas\chrome`, "//nas/chrome", "/a\nb"} {
		if got, err := Program(bad); !errors.Is(err, ErrPath) {
			t.Errorf("Program(%q) = %q, %v", bad, got, err)
		}
	}
}

// TestRealBrowser needs CHROMIX_GO_BROWSER, the path of a real program. A script
// of the same name moves its window off the screen. Headless mode would not do:
// there the browser outlives its last tab.
func TestRealBrowser(t *testing.T) {
	program := os.Getenv("CHROMIX_GO_BROWSER")
	if program == "" {
		t.Skip("set CHROMIX_GO_BROWSER to the path of a browser program")
	}
	if runtime.GOOS == "windows" {
		t.Skip("the wrapper is a shell script")
	}
	dir := t.TempDir()
	writeFile(t, filepath.Join(dir, filepath.Base(program)), fmt.Sprintf("#!/bin/sh\nexec '%s' --window-position=-32000,-32000 \"$@\"\n", program))
	ctx, cancel := context.WithTimeout(context.Background(), 50*time.Second)
	defer cancel()
	// Nothing listens there: the tab keeps its address and no site is contacted.
	b, p, err := Launch(ctx, Options{Browser: dir}, "http://127.0.0.1:9/first?a=1&b=2")
	if err != nil {
		t.Fatal(err)
	}
	defer b.Close(ctx)
	version, err := b.Version(ctx)
	t.Log(b.Endpoint(), version, err)
	second, err := b.Open(ctx, "http://127.0.0.1:9/second?a=1&b=2")
	if err != nil {
		t.Fatal(err)
	}
	info, err := second.WaitFor(ctx, func(i Info) bool { return strings.HasSuffix(i.URL, "/second?a=1&b=2") })
	if err != nil {
		t.Fatalf("%+v, %v", info, err)
	}
	if err := second.Activate(ctx); err != nil {
		t.Error(err)
	}
	if err := p.Close(ctx); err != nil {
		t.Error(err)
	}
	for range 20 {
		if _, err = p.Info(ctx); errors.Is(err, ErrClosed) {
			break
		}
		time.Sleep(250 * time.Millisecond)
	}
	if !errors.Is(err, ErrClosed) {
		t.Errorf("a closed tab: %v", err)
	}
	if err := b.Close(ctx); err != nil {
		t.Error(err)
	}
	if _, err = b.Pages(ctx); !errors.Is(err, ErrClosed) {
		t.Errorf("the browser is still running: %v", err)
	}
}

func TestWSLPaths(t *testing.T) {
	if _, err := exec.LookPath("wslpath"); err != nil {
		t.Skip("not inside WSL")
	}
	local, err := localPath(`C:\Windows\System32`)
	if err != nil {
		t.Fatal(err)
	}
	if back, err := windowsPath(local); err != nil || back != `C:\Windows\System32` {
		t.Errorf("windowsPath = %q, %v", back, err)
	}
	if _, err := windowsPath(t.TempDir()); !errors.Is(err, ErrPath) {
		t.Errorf("a folder inside WSL: %v", err)
	}
}
