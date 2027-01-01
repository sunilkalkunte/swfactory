#!/bin/sh
# Runs a hook script. Where python3 is missing or does not work, it stays out of the way, except that the guard
# then blocks in a repository the factory is set up in. Shell builtins only: PATH may hold very little.
python3 "${0%/*}/$1"
code=$?
case $code in 0|2) exit $code ;; esac
for dir in "$PWD" "$CLAUDE_PROJECT_DIR"; do
  while [ -n "$dir" ]; do
    if [ -f "$dir/factory.config.json" ]; then
      [ "$1" = guard.py ] || exit $code
      echo "Blocked by swfactory: it could not run its guard. It needs a working python3, 3.9 or later. Install one, or disable the plugin from your own terminal." >&2
      exit 2
    fi
    parent=${dir%/*}
    [ "$parent" = "$dir" ] && break
    dir=$parent
  done
done
exit 0
