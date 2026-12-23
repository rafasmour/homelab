#!/bin/sh
# cmdStop of comfyui_auto. llama-swap does not see a render as activity (it runs after the request has returned), so without
# this wait a chat request would kill it. Waits until ComfyUI's queue is empty, then stops the container. config.yaml's
# unloadTimeout is the upper limit. An unreachable ComfyUI (6 tries) is stopped at once.
fails=0
while [ "$fails" -lt 6 ]; do
  if q=$(wget -q -T 10 -O - http://comfyui:8188/queue 2>/dev/null); then
    fails=0
    case "$(echo "$q" | tr -d ' \n')" in
      *'"queue_running":[]'*) case "$(echo "$q" | tr -d ' \n')" in *'"queue_pending":[]'*) break ;; esac ;;
    esac
  else
    fails=$((fails + 1))
  fi
  sleep 2
done
exec docker stop -t 20 comfyui
