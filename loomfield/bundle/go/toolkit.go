package main

import (
	"bytes"
	"context"
	"encoding/csv"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"slices"
	"strings"
	"time"

	"github.com/shopspring/decimal"
)

type totals map[string]map[string]string

func expenseTotals(value any) (any, error) {
	record, ok := value.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("provide an object with a CSV string")
	}
	input, ok := record["csv"].(string)
	if !ok {
		return nil, fmt.Errorf("provide a CSV string")
	}
	reader := csv.NewReader(strings.NewReader(input))
	header, err := reader.Read()
	if err != nil {
		return nil, err
	}
	category := slices.Index(header, "category")
	amount := slices.Index(header, "amount")
	currency := slices.Index(header, "currency")
	if category < 0 || amount < 0 || currency < 0 {
		return nil, fmt.Errorf("CSV needs category, amount and currency columns")
	}
	type money struct {
		total  decimal.Decimal
		places int32
	}
	sums := make(map[string]map[string]money)
	for line := 2; ; line++ {
		row, err := reader.Read()
		if err == io.EOF {
			break
		}
		if err != nil {
			return nil, err
		}
		cost, err := decimal.NewFromString(strings.TrimSpace(row[amount]))
		cat := strings.TrimSpace(row[category])
		cur := strings.ToUpper(strings.TrimSpace(row[currency]))
		if err != nil || cat == "" || cur == "" || cost.Exponent() < -1000 || cost.Exponent() > 1000 {
			return nil, fmt.Errorf("invalid expense on row %d", line)
		}
		if sums[cur] == nil {
			sums[cur] = make(map[string]money)
		}
		previous := sums[cur][cat]
		sums[cur][cat] = money{previous.total.Add(cost), max(previous.places, -cost.Exponent())}
	}
	result := make(totals)
	for cur, categories := range sums {
		result[cur] = make(map[string]string)
		for cat, amount := range categories {
			result[cur][cat] = amount.total.StringFixed(amount.places)
		}
	}
	return result, nil
}

func formatTotals(value any) (any, error) {
	encoded, err := json.Marshal(value)
	if err != nil {
		return nil, err
	}
	var values totals
	if err = json.Unmarshal(encoded, &values); err != nil {
		return nil, err
	}
	var lines []string
	for currency, categories := range values {
		for category, amount := range categories {
			lines = append(lines, fmt.Sprintf("%s · %s: %s", currency, category, amount))
		}
	}
	slices.Sort(lines)
	return strings.Join(lines, "\n"), nil
}

var pathField = regexp.MustCompile(`\{([a-zA-Z_]\w*)\}`)
var httpClient = &http.Client{Timeout: 90 * time.Second, CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
	return http.ErrUseLastResponse
}}

func runHTTP(ctx context.Context, definition toolDefinition, value any) (any, error) {
	method := definition.Method
	if method == "" {
		method = http.MethodGet
	}
	fields := make(map[string]any)
	record, hasFields := value.(map[string]any)
	for key, value := range record {
		fields[key] = value
	}
	var missing string
	endpoint := pathField.ReplaceAllStringFunc(definition.URL, func(match string) string {
		key := match[1 : len(match)-1]
		entry, ok := fields[key]
		if !ok {
			missing = key
			return match
		}
		delete(fields, key)
		return strings.ReplaceAll(url.QueryEscape(fmt.Sprint(entry)), "+", "%20")
	})
	if missing != "" {
		return nil, fmt.Errorf("missing URL path parameter %s", missing)
	}
	parsed, err := url.Parse(endpoint)
	if err != nil {
		return nil, err
	}
	var body io.Reader
	if method == http.MethodGet {
		query := parsed.Query()
		for key, value := range fields {
			if list, ok := value.([]any); ok {
				for _, item := range list {
					query.Add(key, fmt.Sprint(item))
				}
			} else {
				query.Add(key, fmt.Sprint(value))
			}
		}
		parsed.RawQuery = query.Encode()
	} else {
		if hasFields {
			value = fields
		}
		encoded, err := json.Marshal(value)
		if err != nil {
			return nil, err
		}
		body = bytes.NewReader(encoded)
	}
	request, err := http.NewRequestWithContext(ctx, method, parsed.String(), body)
	if err != nil {
		return nil, err
	}
	request.Header.Set("Content-Type", "application/json")
	if definition.Secret != "" {
		name := strings.ToUpper(definition.Secret)
		key := os.Getenv(name)
		if key == "" {
			return nil, fmt.Errorf("connect %s or set it in your environment", name)
		}
		request.Header.Set("Authorization", "Bearer "+key)
	}
	response, err := httpClient.Do(request)
	if err != nil {
		return nil, err
	}
	defer response.Body.Close()
	if response.StatusCode >= 300 {
		return nil, fmt.Errorf("operation returned HTTP %d", response.StatusCode)
	}
	output, err := io.ReadAll(io.LimitReader(response.Body, 4_000_001))
	if err != nil {
		return nil, err
	}
	if len(output) > 4_000_000 {
		return nil, fmt.Errorf("response exceeded 4 MB")
	}
	if len(output) == 0 {
		return nil, nil
	}
	var result any
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, err
	}
	return result, nil
}

func (r runtime) runTool(ctx context.Context, name string, value any) (any, error) {
	definition, ok := r.project.Tools[name]
	if !ok {
		return nil, fmt.Errorf("unknown tool %s", name)
	}
	trace("tool", map[string]any{"name": name})
	switch definition.Kind {
	case "expenses":
		return expenseTotals(value)
	case "format_totals":
		return formatTotals(value)
	case "http":
		if definition.Method != "" && definition.Method != http.MethodGet && !r.allowed[definition.Method+" "+definition.URL] {
			return nil, fmt.Errorf("review permission for this API write")
		}
		return runHTTP(ctx, definition, value)
	default:
		return nil, fmt.Errorf("unsupported tool type %s", definition.Kind)
	}
}
