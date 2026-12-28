#!/bin/bash
# Builds the test app with the Guard's Gradle wrapper. Java needs a short folder outside AppData on this machine.
cd "$(dirname "$0")/../../guard" || exit 1
export JAVA_HOME="$(cygpath -m "$HOME")/.jdks/openjdk-17.0.2"
mkdir -p "$HOME/.jtmp"; export JAVA_TOOL_OPTIONS="-Djdk.net.unixdomain.tmpdir=$(cygpath -m "$HOME")/.jtmp"
exec ./gradlew -p ../experiments/push-test --console=plain -q -Dorg.gradle.jvmargs=-Xmx1024m \
  -Pkotlin.compiler.execution.strategy=in-process -PvapidPublicKey="$(node ../experiments/push-test/send.mjs key)" "$@"
