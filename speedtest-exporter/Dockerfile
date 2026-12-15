FROM golang:1.27.5-alpine AS build
WORKDIR /src
COPY go.mod go.sum ./
RUN go mod download
COPY *.go ./
RUN CGO_ENABLED=0 go build -trimpath -ldflags="-s -w" -o /speedtest-exporter .

FROM gcr.io/distroless/static-debian12:nonroot
COPY --from=build /speedtest-exporter /speedtest-exporter
EXPOSE 9877
HEALTHCHECK --interval=60s --timeout=10s CMD ["/speedtest-exporter", "-healthcheck"]
ENTRYPOINT ["/speedtest-exporter"]
