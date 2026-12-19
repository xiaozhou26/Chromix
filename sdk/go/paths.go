package chromix

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strings"
)

// programs are the names accepted as a browser, in the order a folder is
// searched. Chromix keeps Chromium's program name; chromix is its launcher.
var programs = []string{
	"chrome.exe", "chromium.exe", "msedge.exe", "chrome", "chromix", "chromium",
	"google-chrome", "microsoft-edge", "msedge", "Chromium.app/Contents/MacOS/Chromium",
	"Contents/MacOS/Chromium",
}

// Program finds the browser in a folder, or checks the program at that path, and
// returns the path this process can run. Use it to check a setting early.
func Program(path string) (string, error) {
	program, _, err := findProgram(path)
	return program, err
}

func findProgram(path string) (program string, windows bool, err error) {
	if strings.TrimSpace(path) == "" {
		return "", false, fmt.Errorf("%w: no folder given", ErrNotFound)
	}
	local, err := localPath(path)
	if err != nil {
		return "", false, err
	}
	info, err := os.Stat(local)
	if err != nil {
		return "", false, fmt.Errorf("%w: %s", ErrNotFound, strings.TrimSpace(path))
	}
	isWindows := func(p string) bool { return strings.EqualFold(filepath.Ext(p), ".exe") }
	if !info.IsDir() {
		name := strings.ToLower(filepath.Base(local))
		if !slices.Contains(programs, name) {
			return "", false, fmt.Errorf("%w: %s is not Chromix, Chrome, Chromium or Edge", ErrNotFound, filepath.Base(local))
		}
		return local, isWindows(local), nil
	}
	// The archives hold a chromix folder, so the folder around it works as well.
	for _, sub := range []string{"", "chromix"} {
		for _, name := range programs {
			file := filepath.Join(local, sub, filepath.FromSlash(name))
			if st, err := os.Stat(file); err == nil && st.Mode().IsRegular() {
				return file, isWindows(file), nil
			}
		}
	}
	return "", false, fmt.Errorf("%w in %s", ErrNotFound, strings.TrimSpace(path))
}

// isChromix looks for the license file or launcher of a Chromix archive.
func isChromix(program string) bool {
	dir := filepath.Dir(program)
	dirs := []string{dir}
	if filepath.Base(dir) == "MacOS" { // <archive>/Chromium.app/Contents/MacOS
		dirs = append(dirs, filepath.Dir(filepath.Dir(filepath.Dir(dir))))
	}
	for _, dir := range dirs {
		for _, name := range []string{"LICENSE.chromix", "chromix.cmd", "chromix"} {
			if st, err := os.Stat(filepath.Join(dir, name)); err == nil && st.Mode().IsRegular() {
				return true
			}
		}
	}
	return false
}

// localPath turns a path as a person writes it into one this process can open.
func localPath(path string) (string, error) {
	path = strings.TrimSpace(path)
	if strings.ContainsAny(path, "\x00\r\n") {
		return "", fmt.Errorf("%w: control characters", ErrPath)
	}
	if strings.HasPrefix(path, `\\`) || strings.HasPrefix(path, "//") {
		return "", fmt.Errorf("%w: network shares are not supported, use a folder on a local disk", ErrPath)
	}
	if filepath.IsAbs(path) {
		return filepath.Clean(path), nil
	}
	if len(path) < 3 || path[1] != ':' || (path[2] != '\\' && path[2] != '/') {
		return "", fmt.Errorf("%w: a full path is needed", ErrPath)
	}
	out, err := exec.Command("wslpath", "-u", path).Output()
	if err != nil {
		return "", fmt.Errorf("%w: a Windows path works only on that Windows computer or inside its WSL", ErrPath)
	}
	return strings.TrimSpace(string(out)), nil
}

// windowsPath is the reverse, for the arguments of a Windows program.
func windowsPath(path string) (string, error) {
	out, err := exec.Command("wslpath", "-w", path).Output()
	if err != nil {
		return "", fmt.Errorf("%w: wslpath failed", ErrPath)
	}
	result := strings.TrimSpace(string(out))
	if strings.HasPrefix(result, `\\`) {
		return "", fmt.Errorf("%w: a Windows browser needs its data folder on a Windows disk", ErrPath)
	}
	return result, nil
}

// windowsTool finds a program that ships with Windows. The PATH of a service
// inside WSL does not always include the Windows folders.
func windowsTool(name string) string {
	if p, err := exec.LookPath(name); err == nil {
		return p
	}
	if p, err := localPath(`C:\Windows\System32\` + name); err == nil {
		return p
	}
	return name
}

// temporaryProfile creates a folder for one launch, on a Windows disk for a
// Windows browser.
func temporaryProfile(prefix string) (string, error) {
	base := ""
	if prefix == windowsPrefix {
		out, err := exec.Command(windowsTool("cmd.exe"), "/c", "echo %TEMP%").Output()
		if err != nil {
			return "", fmt.Errorf("chromix: find the Windows temporary folder: %w", err)
		}
		if base, err = localPath(string(out)); err != nil {
			return "", err
		}
	}
	dir, err := os.MkdirTemp(base, "chromix-")
	if err != nil {
		return "", fmt.Errorf("chromix: create a temporary data folder: %w", err)
	}
	return dir, nil
}
