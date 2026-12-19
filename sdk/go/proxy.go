package chromix

import (
	"encoding/json"
	"fmt"
	"net/url"
	"strconv"
	"strings"
	"unicode/utf8"
)

// socksAuthEnv carries SOCKS5 credentials to Chromix, as in the Python and Node
// SDKs. The command line would show them to every process on the machine.
const socksAuthEnv = "CHROMIX_SOCKS5_AUTH"

// parseProxy splits a proxy into the --proxy-server value and the credentials.
// Its errors never repeat the proxy.
func parseProxy(raw string) (server, credentials string, err error) {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return "", "", nil
	}
	if !strings.Contains(raw, "://") {
		raw = "http://" + raw
	}
	u, err := url.Parse(raw)
	if err != nil || u.Hostname() == "" || strings.Trim(u.Path, "/") != "" || u.RawQuery != "" || u.Fragment != "" ||
		strings.ContainsAny(u.Host, ",;= ") {
		return "", "", fmt.Errorf("%w: expected host:port or socks5://user:password@host:port", ErrProxy)
	}
	switch u.Scheme {
	case "socks5", "socks5h":
		u.Scheme = "socks5"
	case "http", "https", "socks4":
	default:
		return "", "", fmt.Errorf("%w: the scheme must be http, https, socks4 or socks5", ErrProxy)
	}
	port := 1080
	if p := u.Port(); p != "" {
		if port, err = strconv.Atoi(p); err != nil || port < 1 || port > 65535 {
			return "", "", fmt.Errorf("%w: invalid port", ErrProxy)
		}
	}
	// The browser compares the host with its own lower-case form of it.
	server = u.Scheme + "://" + strings.ToLower(u.Host)
	if u.User == nil {
		return server, "", nil
	}
	if u.Scheme != "socks5" {
		return "", "", fmt.Errorf("%w: only a SOCKS5 proxy can have a user name and password", ErrProxy)
	}
	password, _ := u.User.Password()
	for _, value := range []string{u.User.Username(), password} {
		if len(value) < 1 || len(value) > 255 || !utf8.ValidString(value) {
			return "", "", fmt.Errorf("%w: the user name and password must each have 1 to 255 bytes", ErrProxy)
		}
	}
	out, err := json.Marshal(map[string]any{"version": 1, "host": strings.ToLower(u.Hostname()),
		"port": port, "username": u.User.Username(), "password": password})
	return server, string(out), err
}
