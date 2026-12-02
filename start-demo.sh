#!/bin/sh
set -eu

cd "$(dirname "$0")"
unset RESEARCH_OWNER_SECRET RESEARCH_PORT RESEARCH_PYTHON_IMAGE
project=research-intelligence-demo
config=.env.demo
command=${1:-start}
if [ "$#" -gt 1 ] || { [ "$command" != start ] && [ "$command" != stop ]; }; then
    printf '%s\n' 'Usage: sh start-demo.sh [start|stop]' >&2
    exit 1
fi

build=
if [ ! -f "$config" ]; then
    build=--build
    [ "$command" = start ] || { printf '%s\n' 'No .env.demo configuration in this folder.' >&2; exit 1; }
    volumes=$(docker volume ls --filter "label=com.docker.compose.project=$project" --format '{{.Name}}')
    [ -z "$volumes" ] || { printf '%s\n' 'Use the folder with the original .env.demo for this demo project.' >&2; exit 1; }
    umask 077
    secret=$(od -An -N32 -tx1 /dev/urandom | tr -d ' \n')
    (set -C; printf 'RESEARCH_OWNER_SECRET=%s\nRESEARCH_PORT=8766\n' "$secret" > "$config")
fi

port=$(sed -n 's/^RESEARCH_PORT=\([0-9][0-9]*\)$/\1/p' "$config")
if ! grep -Eq '^RESEARCH_OWNER_SECRET=[a-f0-9]{64}$' "$config" ||
    [ "${#port}" -lt 4 ] || [ "${#port}" -gt 5 ] || [ "$port" -lt 1024 ] || [ "$port" -gt 65535 ]; then
    printf '%s\n' 'Check the owner secret and port in .env.demo.' >&2
    exit 1
fi

compose() {
    docker compose --env-file "$config" --project-name "$project" -f compose.yaml "$@"
}
if [ "$command" = stop ]; then
    compose stop
else
    compose up ${build:+"$build"} -d --wait --wait-timeout 90
    compose run --rm --no-deps -T -e RESEARCH_DEMO_SEED=1 api python -m research.demo
    printf 'Open http://127.0.0.1:%s/ and use RESEARCH_OWNER_SECRET from .env.demo.\n' "$port"
fi
