#!/bin/bash
# Every timing in research/11-scoreboard.md: scoreboard.sh PASSES [TOOLS_FAST]
# Each line below is one short run under the lock. Passes are repeated, so slow drift of the machine
# hits every tool alike; within a line the tools run in random order. Read with: board.py
cd "$(dirname "$0")" || exit 1
F=${2:-fzf,sk,tv,zf,fzy}                        # tools with a counter that finish in time
L=$(echo "$F" | tr , '\n' | grep -E 'fzf|bff|sk|tv' | paste -sd, -)      # these show a list while loading
C=$(echo "$F" | tr , '\n' | grep -E 'fzf|bff|sk|zf|fzy' | paste -sd, -)  # these have a filter mode
run() { lockf -k .lock python3 score.py "$@" >> results/log.txt 2>&1; }
mkdir -p results
for p in $(seq "$1"); do
  echo "pass $p $(date +%T) $(uptime | sed 's/.*averages*: //')" >> results/log.txt
  run start paths-10.txt - $F,peco,gum --rounds 2
  run start paths-100k.txt - $F,peco
  run keys paths-100k.txt srvauth $F
  for t in ${F//,/ }; do run keys paths-2m.txt srvauth $t; done
  run burst paths-100k.txt srvauth $F
  run burst paths-2m.txt srvauth $F
  run stream 1000000 0 $L,peco
  run stream 200000 4 $L
  run quit paths-2m.txt s $F
  run quitload 500000 - $F
  for q in s srvauth zzzqqq; do run filter paths-2m.txt $q $C,sk-frizbee,bfzf; done
  for q in f frwkbun; do run filter paths-real.txt $q $C,sk-frizbee,bfzf; done
  run filter paths-10.txt s $C,sk-frizbee,bfzf --rounds 2
  run filter paths-100k.txt srvauth $C,sk-frizbee,bfzf --rounds 2
  run filter log-200k.txt tokenwrk $C,sk-frizbee,bfzf
  run filter unicode-200k.txt файл $C,sk-frizbee,bfzf
  run filter unicode-200k.txt zurich $C,sk-frizbee,bfzf
  if [ $((p % 2)) = 1 ]; then
    for t in ${F//,/ }; do run keys paths-real.txt frwkbun $t; done
    run keys real-100k.txt frwkbun $F
    run keys log-200k.txt tokenwrk $F
    run keys unicode-200k.txt файл $F
    run keys paths-100k.txt srvauth peco
    run keys paths-10.txt s $F,peco --rounds 2
    for t in ${F//,/ } peco gum; do run idle paths-100k.txt 10 $t; done
  fi
  [ $((p % 4)) = 1 ] && run keys paths-2m.txt srvauth peco
done
