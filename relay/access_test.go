package main

import (
	"net/http"
	"net/http/httptest"
	"testing"
)

// Runs without PostgreSQL: the Host/Origin guard rejects before any handler runs.
func TestAccessPolicyDefaultsAndOptIn(t *testing.T) {
	saved := access
	t.Cleanup(func() { access = saved })
	handler := (&API{}).routes()
	status := func(host, origin string) int {
		r := httptest.NewRequest("GET", "/jobs/x", nil)
		r.Host = host
		if origin != "" {
			r.Header.Set("Origin", origin)
		}
		w := httptest.NewRecorder()
		func() {
			// Allowed requests reach a handler with a nil store; only the guard result matters here.
			defer func() { recover() }()
			handler.ServeHTTP(w, r)
		}()
		return w.Code
	}

	access = newAccessPolicy("", "")
	if status("relay:8080", "") != http.StatusForbidden {
		t.Fatal("default policy must reject non-localhost Host")
	}
	if status("localhost:8080", "http://web:3000") != http.StatusForbidden {
		t.Fatal("default policy must reject unlisted Origin")
	}

	access = newAccessPolicy(" relay , relay.roadlab.svc ", "http://web:3000")
	if status("relay:8080", "") == http.StatusForbidden || status("relay.roadlab.svc", "") == http.StatusForbidden {
		t.Fatal("opted-in hosts must pass the guard")
	}
	if status("localhost:8080", "http://web:3000") == http.StatusForbidden {
		t.Fatal("opted-in origin must pass the guard")
	}
	if status("evil.example:8080", "") != http.StatusForbidden {
		t.Fatal("unlisted host must still be rejected")
	}
}

func TestCheckBind(t *testing.T) {
	if checkBind("127.0.0.1:8080", "") != nil {
		t.Fatal("loopback must always be allowed")
	}
	if checkBind("0.0.0.0:8080", "") == nil {
		t.Fatal("non-loopback bind without an explicit host allowlist must be refused")
	}
	if checkBind("0.0.0.0:8080", "relay") != nil {
		t.Fatal("non-loopback bind with an allowlist must be accepted")
	}
}
