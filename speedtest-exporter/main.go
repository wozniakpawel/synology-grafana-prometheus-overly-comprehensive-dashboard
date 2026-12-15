// speedtest-exporter runs a speedtest.net test each time Prometheus scrapes
// /metrics and reports the result. It is a drop-in replacement for
// danopstech/speedtest_exporter (and the aaronmwelborn fork): same port and
// same metric names, so the Synology dashboard works unchanged.
//
// Units: speedtest_download_speed_Bps and speedtest_upload_speed_Bps carry
// bits per second (SI), despite the "Bps" in the name, because that is what
// the dashboard panels (unit "bps") have always expected.
package main

import (
	"context"
	"flag"
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"strconv"
	"sync"
	"time"

	"github.com/google/uuid"
	"github.com/prometheus/client_golang/prometheus"
	"github.com/prometheus/client_golang/prometheus/promhttp"
	"github.com/showwin/speedtest-go/speedtest"
)

const namespace = "speedtest"

var resultLabels = []string{
	"test_uuid", "user_lat", "user_lon", "user_ip", "user_isp",
	"server_lat", "server_lon", "server_id", "server_name", "server_country", "distance",
}

var (
	upDesc       = prometheus.NewDesc(namespace+"_up", "Was the last speedtest successful.", []string{"test_uuid"}, nil)
	durationDesc = prometheus.NewDesc(namespace+"_scrape_duration_seconds", "Time taken by the last speedtest.", []string{"test_uuid"}, nil)
	latencyDesc  = prometheus.NewDesc(namespace+"_latency_seconds", "Measured latency on the last speedtest.", resultLabels, nil)
	jitterDesc   = prometheus.NewDesc(namespace+"_jitter_seconds", "Measured jitter on the last speedtest.", resultLabels, nil)
	downloadDesc = prometheus.NewDesc(namespace+"_download_speed_Bps", "Last download speed in bits per second.", resultLabels, nil)
	uploadDesc   = prometheus.NewDesc(namespace+"_upload_speed_Bps", "Last upload speed in bits per second.", resultLabels, nil)
)

type result struct {
	at       time.Time
	ok       bool
	uuid     string
	duration time.Duration
	labels   []string
	latency  time.Duration
	jitter   time.Duration
	download float64 // bits/s
	upload   float64 // bits/s
}

type exporter struct {
	serverID    int
	minInterval time.Duration
	timeout     time.Duration

	mu   sync.Mutex
	last *result
}

func (e *exporter) Describe(ch chan<- *prometheus.Desc) {
	for _, d := range []*prometheus.Desc{upDesc, durationDesc, latencyDesc, jitterDesc, downloadDesc, uploadDesc} {
		ch <- d
	}
}

func (e *exporter) Collect(ch chan<- prometheus.Metric) {
	r := e.result()
	up := 0.0
	if r.ok {
		up = 1
	}
	ch <- prometheus.MustNewConstMetric(upDesc, prometheus.GaugeValue, up, r.uuid)
	if !r.ok {
		return
	}
	ch <- prometheus.MustNewConstMetric(durationDesc, prometheus.GaugeValue, r.duration.Seconds(), r.uuid)
	ch <- prometheus.MustNewConstMetric(latencyDesc, prometheus.GaugeValue, r.latency.Seconds(), r.labels...)
	ch <- prometheus.MustNewConstMetric(jitterDesc, prometheus.GaugeValue, r.jitter.Seconds(), r.labels...)
	ch <- prometheus.MustNewConstMetric(downloadDesc, prometheus.GaugeValue, r.download, r.labels...)
	ch <- prometheus.MustNewConstMetric(uploadDesc, prometheus.GaugeValue, r.upload, r.labels...)
}

// result returns the cached result if it is younger than minInterval
// (protects the line from back-to-back tests, e.g. two Prometheus servers or
// someone refreshing /metrics in a browser), otherwise runs a new test.
// The mutex makes concurrent scrapes wait for one test instead of starting two.
func (e *exporter) result() *result {
	e.mu.Lock()
	defer e.mu.Unlock()
	if e.last != nil && time.Since(e.last.at) < e.minInterval {
		return e.last
	}
	ctx, cancel := context.WithTimeout(context.Background(), e.timeout)
	defer cancel()
	e.last = e.run(ctx)
	return e.last
}

func (e *exporter) run(ctx context.Context) *result {
	start := time.Now()
	r := &result{at: start, uuid: uuid.NewString()}
	fail := func(step string, err error) *result {
		log.Printf("speedtest failed at %s: %v", step, err)
		return r
	}

	client := speedtest.New()
	user, err := client.FetchUserInfoContext(ctx)
	if err != nil {
		return fail("user info", err)
	}
	servers, err := client.FetchServerListContext(ctx)
	if err != nil {
		return fail("server list", err)
	}
	ids := []int{}
	if e.serverID > 0 {
		ids = []int{e.serverID}
	}
	targets, err := servers.FindServer(ids)
	if err != nil || len(targets) == 0 {
		return fail("server selection", err)
	}
	s := targets[0]
	if e.serverID > 0 && s.ID != strconv.Itoa(e.serverID) {
		return fail("server selection", fmt.Errorf("server %d not available (got %s)", e.serverID, s.ID))
	}
	if err := s.PingTestContext(ctx, nil); err != nil {
		return fail("ping", err)
	}
	if err := s.DownloadTestContext(ctx); err != nil {
		return fail("download", err)
	}
	if err := s.UploadTestContext(ctx); err != nil {
		return fail("upload", err)
	}

	r.ok = true
	r.duration = time.Since(start)
	r.latency = s.Latency
	r.jitter = s.Jitter
	r.download = float64(s.DLSpeed) * 8
	r.upload = float64(s.ULSpeed) * 8
	// user_ip is left empty on purpose: there is no reason to store the
	// public IP address in Prometheus. The label is kept so that queries and
	// dashboards written for the old exporter still match.
	r.labels = []string{
		r.uuid, user.Lat, user.Lon, "", user.Isp,
		s.Lat, s.Lon, s.ID, s.Name, s.Country, fmt.Sprintf("%f", s.Distance),
	}
	log.Printf("speedtest ok: server %s (%s), latency %s, download %.1f Mbit/s, upload %.1f Mbit/s, took %s",
		s.ID, s.Name, s.Latency, r.download/1e6, r.upload/1e6, r.duration.Round(time.Second))
	return r
}

func envInt(name string, def int) int {
	if v := os.Getenv(name); v != "" {
		if n, err := strconv.Atoi(v); err == nil {
			return n
		}
		log.Fatalf("%s must be a number, got %q", name, v)
	}
	return def
}

func main() {
	listen := flag.String("listen", ":9877", "address to listen on")
	healthcheck := flag.Bool("healthcheck", false, "check that the exporter answers on /healthz and exit (for Docker healthchecks)")
	flag.Parse()

	if *healthcheck {
		_, port, err := net.SplitHostPort(*listen)
		if err != nil {
			os.Exit(1)
		}
		resp, err := (&http.Client{Timeout: 5 * time.Second}).Get("http://127.0.0.1:" + port + "/healthz")
		if err != nil || resp.StatusCode != http.StatusOK {
			os.Exit(1)
		}
		os.Exit(0)
	}

	e := &exporter{
		serverID:    envInt("SPEEDTEST_SERVER_ID", 0),
		minInterval: time.Duration(envInt("SPEEDTEST_MIN_INTERVAL_SECONDS", 300)) * time.Second,
		timeout:     time.Duration(envInt("SPEEDTEST_TIMEOUT_SECONDS", 90)) * time.Second,
	}
	reg := prometheus.NewRegistry()
	reg.MustRegister(e)

	mux := http.NewServeMux()
	mux.Handle("/metrics", promhttp.HandlerFor(reg, promhttp.HandlerOpts{}))
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, _ *http.Request) { fmt.Fprintln(w, "ok") })
	mux.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) {
		fmt.Fprintln(w, "speedtest-exporter: /metrics runs a speedtest (takes ~30s), /healthz is a liveness check")
	})

	log.Printf("listening on %s (server id %d, min interval %s, timeout %s)", *listen, e.serverID, e.minInterval, e.timeout)
	srv := &http.Server{Addr: *listen, Handler: mux, ReadHeaderTimeout: 10 * time.Second}
	log.Fatal(srv.ListenAndServe())
}
