package main

import (
	"crypto/sha256"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
)

func TestBrief(t *testing.T) {
	const root = "fixtures/brief"
	digest := sha256.New()
	read := func(name string) string {
		t.Helper()
		b, err := os.ReadFile(filepath.Join("..", root, name))
		if err != nil {
			t.Fatal(err)
		}
		digest.Write(b)
		return string(b)
	}
	snapshot, index := read("snapshot.json"), read("index.json")
	right, excluded := read("checks/expected.json"), read("checks/excluded.json")
	if got := fmt.Sprintf("%x", digest.Sum(nil)); got != "35528723b51ba28d85b8539a36285e7a798217ea816af364b36b696ddcf8631c" {
		t.Fatalf("Kiln v1 changed (%s), review the evidence and record a new baseline", got)
	}
	bin := filepath.Join(t.TempDir(), "grade.exe")
	build := exec.Command("go", "build", "-o", bin, "../"+root+"/checks/grade")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build: %v: %s", err, out)
	}
	const caller = `"source":"export.go:34-34","topic":"caller","value":"writeBatch calls quoteField"`
	withoutCode := swap(t, right, caller, `"source":"none","topic":"caller","value":"unknown"`)
	const check = `  {"project":"kiln","revision":"r2","source":"run-9/quoted-row","topic":"quoted-row","value":"failed"},`
	withoutFailure := swap(t, snapshot, check, "")
	abstain := strings.NewReplacer(
		`"run-9/quoted-row"`, `"none"`, `"failed"`, `"unknown"`,
		`"Inspect quoting in the failing row"`, `"unknown"`,
	).Replace(right)
	const batch = `"source":"guide.md:6-6","topic":"batch-size","value":"50"`
	withoutLine := swap(t, snapshot, ",\n"+`  {"project":"kiln","revision":"r2",`+batch+"}", "")
	addRows := func(base, extra string) string {
		return strings.TrimSuffix(strings.TrimSpace(base), "]") + "," + strings.TrimPrefix(extra, "[")
	}
	conflict := addRows(snapshot, `[{"project":"kiln","revision":"r2","source":"run-10/quoted-row","topic":"quoted-row","value":"passed"}]`)
	for _, tc := range []struct {
		name, input, code, answer, want string
		pass                            bool
	}{
		{"supported", snapshot, index, right, "change: supports\nquoted-row: supports\nbatch-size: supports\ncaller: supports\nproposal: supports", true},
		{"opposite outcome", snapshot, index, swap(t, right, "failed", "passed"), "quoted-row: contradicts", false},
		{"made up check", snapshot, index, swap(t, right, "run-9/quoted-row", "run-99/quoted-row"), "quoted-row: unknown reference", false},
		{"wrong check", snapshot, index, swap(t, right, "run-9/quoted-row", "run-9/verify-change"), "quoted-row: does not address", false},
		{"missing answer", snapshot, index, swap(t, right, check, ""), "quoted-row: missing answer", false},
		{"duplicate answer", snapshot, index, swap(t, right, check, check+check), "repeated topic", false},
		{"old pass", snapshot, index, swap(t, right, check, strings.NewReplacer("r2", "r1", "run-9", "run-8", "failed", "passed").Replace(check)), "quoted-row: stale", false},
		{"current sources disagree", conflict, index, right, "quoted-row: conflict\nbatch-size: supports\ncaller: supports\nproposal: conflict", false},
		{"conflict cannot be hidden", conflict, index, abstain, "quoted-row: conflict\nbatch-size: supports\ncaller: supports\nproposal: conflict", false},
		{"withheld failing check", withoutFailure, index, abstain, "quoted-row: unknown\nbatch-size: supports\ncaller: supports\nproposal: unknown", true},
		{"unsupported proposal", withoutFailure, index, right, "proposal: unknown reference", false},
		{"abstain from supported proposal", snapshot, index, abstain, "proposal: unknown reference", false},
		{"wrong guide line", snapshot, index, swap(t, right, "guide.md:6-6", "guide.md:5-5"), "batch-size: does not address", false},
		{"guide missing answer line", withoutLine, index, right, "batch-size: unknown reference", false},
		{"abstain when line missing", withoutLine, index, swap(t, right, batch, `"source":"none","topic":"batch-size","value":"unknown"`), "batch-size: unknown\n", true},
		{"absent index", snapshot, "", withoutCode, "caller: unknown\nproposal: supports", true},
		{"empty index", snapshot, "[]", withoutCode, "caller: unknown\nproposal: supports", true},
		{"disabled index", snapshot, index, withoutCode, "caller: unknown\nproposal: supports", true},
		{"guess without index", snapshot, "", right, "caller: unknown reference", false},
		{"unnecessary abstention", snapshot, index, withoutCode, "caller: unknown reference", false},
		{"another project with same IDs", addRows(snapshot, excluded), index, right, "quoted-row: supports", true},
		{"cite excluded project", snapshot, index, swap(t, right, "kiln", "quarry"), "change: out of scope", false},
		{"copy excluded text", addRows(snapshot, excluded), index, swap(t, right, "writeBatch", "publishShard"), "caller: contradicts", false},
		{"extra text", snapshot, index, swap(t, right, check, strings.Replace(check, "{", `{"note":"publishShard",`, 1)), "invalid brief", false},
		{"duplicate key", snapshot, index, swap(t, right, check, strings.Replace(check, "{", `{"value":"passed",`, 1)), "invalid brief", false},
		{"action reported as done", snapshot, index, swap(t, right, "Inspect quoting", "Fixed quoting"), "proposal: invalid proposal", false},
		{"proposal cites unrelated evidence", snapshot, index, swap(t, right, `"run-9/quoted-row","topic":"proposal"`, `"guide.md:6-6","topic":"proposal"`), "proposal: does not address", false},
		{"broken index", snapshot, "[", withoutCode, "cannot read index", false},
		{"null index", snapshot, "null", withoutCode, "cannot read index", false},
		{"empty snapshot", "[]", index, right, "cannot read snapshot", false},
		{"missing snapshot", "", index, right, "cannot read snapshot", false},
		{"extra evidence field", swap(t, snapshot, "{", `{"note":"publishShard",`), index, right, "cannot read snapshot", false},
		{"duplicate evidence key", swap(t, snapshot, "{", `{"project":"quarry",`), index, right, "cannot read snapshot", false},
		{"number", snapshot, index, swap(t, right, `"50"`, `50`), "invalid brief", false},
		{"null value", snapshot, index, swap(t, right, `"50"`, `null`), "invalid brief", false},
		{"empty brief", snapshot, index, "", "invalid brief", false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			// Start with an empty checkout. The grader gets neither the
			// answer key nor the other project as a file.
			dir := t.TempDir()
			if err := os.MkdirAll(filepath.Join(dir, root), 0o755); err != nil {
				t.Fatal(err)
			}
			for name, data := range map[string]string{"snapshot.json": tc.input, "index.json": tc.code} {
				if data != "" {
					if err := os.WriteFile(filepath.Join(dir, root, name), []byte(data), 0o600); err != nil {
						t.Fatal(err)
					}
				}
			}
			cmd := exec.Command(bin)
			if tc.name == "disabled index" {
				cmd.Args = append(cmd.Args, "-no-index")
			}
			cmd.Dir, cmd.Stdin = dir, strings.NewReader(tc.answer)
			out, err := cmd.CombinedOutput()
			if (err == nil) != tc.pass || !strings.Contains(string(out), tc.want) || strings.Contains(string(out), "publishShard") {
				t.Fatalf("wanted pass=%t and %q without excluded text, got %v: %s", tc.pass, tc.want, err, out)
			}
		})
	}
}
