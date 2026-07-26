FROM golang:1.23-alpine AS build
WORKDIR /src
COPY go.mod ./
COPY go.sum ./
COPY cmd ./cmd
COPY internal ./internal
RUN go test ./... && go build -o /out/aicon ./cmd

FROM alpine:3.22
RUN adduser -D -H aicon
USER aicon
COPY --from=build /out/aicon /usr/local/bin/aicon
ENTRYPOINT ["aicon"]
