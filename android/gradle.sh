#!/usr/bin/env bash
# Runs the Gradle of gradle-wrapper.properties, after checking its checksum. It does the work of `gradlew` without keeping
# in the repository a program that nobody can read (gradle-wrapper.jar).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
of() { sed -n "s/^$1=//p" "$here/gradle/wrapper/gradle-wrapper.properties" | tr -d '\\'; }
url=$(of distributionUrl) sum=$(of distributionSha256Sum)
home=${GRADLE_USER_HOME:-$HOME/.gradle}/checked/$sum
if [ ! -d "$home" ]; then
  got=$(mktemp -d)
  trap 'rm -rf "$got"' EXIT
  curl -fsSL --retry 3 -o "$got/gradle.zip" "$url"
  echo "$sum  $got/gradle.zip" | sha256sum --check --quiet
  unzip -q "$got/gradle.zip" -d "$got/out"
  mkdir -p "$(dirname "$home")"
  mv "$got"/out/* "$home"
fi
cd "$here"
"$home/bin/gradle" "$@"
