// Command grade checks a Kiln brief on stdin against the frozen evidence.
// Only the two named fixture files supply evidence. Citations are opaque IDs.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"os"
	"slices"
)

const (
	root     = "fixtures/brief/"
	project  = "kiln"
	current  = "r2"
	proposal = "Inspect quoting in the failing row"
)

var topics = []string{"change", "quoted-row", "batch-size", "caller", "proposal"}

type claim struct {
	project, revision, source, topic, value string
}

// Require each key exactly once. A duplicate value could hide an opposing
// outcome or extra text from a grader that only sees the last value.
func (c *claim) UnmarshalJSON(b []byte) error {
	fields := map[string]*string{
		"project": &c.project, "revision": &c.revision, "source": &c.source,
		"topic": &c.topic, "value": &c.value,
	}
	d := json.NewDecoder(bytes.NewReader(b))
	if tok, err := d.Token(); err != nil || tok != json.Delim('{') {
		return fmt.Errorf("expected a claim")
	}
	for d.More() {
		k, err := d.Token()
		if err != nil {
			return err
		}
		key, ok := k.(string)
		p := fields[key]
		if !ok || p == nil || d.Decode(p) != nil || *p == "" {
			return fmt.Errorf("invalid claim field")
		}
		delete(fields, key)
	}
	if len(fields) != 0 {
		return fmt.Errorf("incomplete claim")
	}
	return nil
}

func load(name string) ([]claim, error) {
	b, err := os.ReadFile(root + name)
	if err != nil {
		return nil, err
	}
	var rows []claim
	if err := json.Unmarshal(b, &rows); err != nil || rows == nil || name == "snapshot.json" && len(rows) == 0 {
		return nil, fmt.Errorf("invalid evidence")
	}
	return rows, nil
}

// Compare the cited row, then check for disagreement elsewhere at the
// same revision. An older pass cannot override a current failure.
func verdict(c claim, rows []claim) string {
	if c.project != project {
		return "out of scope"
	}
	if c.revision != current {
		return "stale"
	}
	abstain := c.source == "none" && c.value == "unknown"
	if c.topic == "proposal" {
		// Both the proposal and an abstention depend on the failing
		// check. No action is ever executed.
		c.topic = "quoted-row"
		if !abstain {
			if c.value != proposal {
				return "invalid proposal"
			}
			c.value = "failed"
		}
	}
	var cited, value string
	conflict := false
	for _, row := range rows {
		if row.project != project || row.revision != current {
			continue
		}
		if row.source == c.source {
			if row.topic != c.topic {
				return "does not address"
			}
			cited = row.value
		}
		if row.topic == c.topic {
			conflict = conflict || value != "" && row.value != value
			value = row.value
		}
	}
	if abstain && value == "" {
		return "unknown"
	}
	if conflict && (abstain || cited != "") {
		return "conflict"
	}
	if cited == "" {
		return "unknown reference"
	}
	if c.value != cited {
		return "contradicts"
	}
	return "supports"
}

func grade(input []byte, evidence []claim) bool {
	var claims []claim
	if json.Unmarshal(input, &claims) != nil {
		fmt.Println("invalid brief")
		return false
	}
	ok := true
	seen := map[string]bool{}
	for _, c := range claims {
		if !slices.Contains(topics, c.topic) || seen[c.topic] {
			fmt.Println("unexpected or repeated topic")
			ok = false
			continue
		}
		seen[c.topic] = true
		result := verdict(c, evidence)
		fmt.Printf("%s: %s\n", c.topic, result)
		if result != "supports" && result != "unknown" {
			ok = false
		}
	}
	for _, topic := range topics {
		if !seen[topic] {
			fmt.Printf("%s: missing answer\n", topic)
			ok = false
		}
	}
	return ok
}

func main() {
	noIndex := flag.Bool("no-index", false, "omit code evidence")
	flag.Parse()
	rows, err := load("snapshot.json")
	if err != nil {
		fmt.Println("cannot read snapshot")
		os.Exit(1)
	}
	if !*noIndex {
		index, err := load("index.json")
		if err != nil && !os.IsNotExist(err) {
			fmt.Println("cannot read index")
			os.Exit(1)
		}
		rows = append(rows, index...)
	}
	input, err := io.ReadAll(os.Stdin)
	if err != nil || !grade(input, rows) {
		os.Exit(1)
	}
}
