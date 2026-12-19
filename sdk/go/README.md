# Chromix for Go

Starts a local Chromix browser in a visible window, opens a page, reads the
address and title of its tabs, and closes them. It is meant for steps a person
completes on screen, such as a bank's 3-D Secure check, while your program waits.

It injects nothing, runs no script in the page, and uses only the standard
library. For page automation use the [Python](../python/README.md) or
[Node](../node/README.md) SDK. Unlike those, it does not download a browser:
extract a [release](../../README.md#downloads-and-platforms) and pass its folder.

```bash
go get github.com/xiaozhou26/Chromix/sdk/go
```

```go
package main

import (
	"context"
	"errors"
	"fmt"
	"log"
	"strings"
	"time"

	chromix "github.com/xiaozhou26/Chromix/sdk/go"
)

func main() {
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()
	browser, page, err := chromix.Launch(ctx, chromix.Options{Browser: `D:\chromix`}, "https://example.com/verify")
	if err != nil {
		log.Fatal(err)
	}
	defer browser.Close(context.Background())

	info, err := page.WaitFor(ctx, func(i chromix.Info) bool {
		return strings.HasPrefix(i.URL, "https://example.com/done")
	})
	if errors.Is(err, chromix.ErrClosed) {
		log.Fatal("the window was closed before the check was finished")
	}
	if err != nil {
		log.Fatal(err)
	}
	fmt.Println(info.Title)
}
```

## Options

| Field | Meaning |
|---|---|
| `Browser` | The folder the archive was extracted to, or the program itself. Inside WSL a Windows path works too. `Program` checks this setting without starting anything. |
| `DataDir` | Keeps cookies and logins. Empty uses a temporary folder that is removed when the browser exits, if your program still runs then. |
| `Proxy` | `host:port`, or a URL with `http`, `https`, `socks4`, `socks5` or `socks5h`. |
| `TrustedSPKI` | Comma-separated base64 SHA-256 public-key hashes whose certificates are accepted despite errors. |

If a browser already runs on `DataDir`, `Launch` opens a new tab in it. That
browser keeps the proxy and certificates it was started with.

A SOCKS5 proxy may carry `user:password@`. The credentials reach Chromix in the
`CHROMIX_SOCKS5_AUTH` environment variable, as in the other SDKs, so they are not
on the command line or in error messages. Chrome and Edge ignore that variable,
so `Launch` returns `ErrProxy` for them.

With Chromix 159 each start has a new random fingerprint, also on a kept
`DataDir`. This package has no setting for it.

## Finding a browser again

`Browser.Endpoint` and `Page.ID` are strings you can store:

```go
page := chromix.Connect(endpoint).Page(id)
info, err := page.Info(ctx) // ErrClosed if the tab or the browser is gone
```

An endpoint holds the browser's local port and is valid only until that browser
exits. Page IDs are random, so a stored page is never mistaken for another one;
`Browser.Close` on an old endpoint could reach a browser that got the same port.

`Close` closes every tab, which ends the browser on Windows and Linux. On macOS
Chromium keeps running without a window; `Close` also quits it when the same
process started it.

## Errors

Check with `errors.Is`: `ErrClosed` (window gone), `ErrNotFound` (no browser in
that folder), `ErrPath` (unusable path), `ErrProxy`, `ErrExited` (the browser quit
at once, for example without a desktop or with its data folder in use).

## Windows browser from WSL

A service inside WSL can start the Windows browser. It cannot reach the Windows
loopback address, so requests go through the `curl.exe` that ships with Windows.
The data folder must be on a Windows disk.

## Tests

```bash
go test ./...
CHROMIX_GO_BROWSER=/path/to/chromix go test -run TestRealBrowser -v .
```

The second line checks a real browser. Its window opens off the screen for a few
seconds.
