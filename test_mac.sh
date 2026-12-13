#!/usr/bin/env bash
# Test solvera w warunkach jury: każdy test jawny w osobnym kontenerze (bez sieci, 2 rdzenie,
# 1 GB, UID 10000, system plików tylko do odczytu), z limitem czasu jury.
#
#   ./test_mac.sh                # wszystkie 45 testów jawnych (ok. 8-10 minut)
#   ./test_mac.sh base K3 L5     # tylko wybrane katalogi albo nazwy testów
#
# Wymaga Dockera, curl, unzip i perla (są w macOS). Wynik: tabela na ekranie i w wyniki_mac.txt.
set -uo pipefail
cd "$(dirname "$0")"
now() { perl -MTime::HiRes=time -e 'printf "%.2f", time'; }
OUT=wyniki_mac.txt
DIAG=diagnostyka_mac.txt   # dziennik z godzinami i stanem Dockera: do wysłania, gdy coś pójdzie nie tak
: > $DIAG
diag() { echo "[$(date '+%H:%M:%S')] $*" >> $DIAG; }
docker_state() {  # co wiemy o silniku Dockera i o komputerze w tej chwili
  {
    echo "=== stan o $(date '+%H:%M:%S'): $1"
    echo "--- docker info:"; docker info 2>&1 | grep -E "Server Version|Operating System|CPUs|Total Memory|Context|ERROR|error|failed|Cannot" | head -8
    echo "--- kontekst:"; docker context ls 2>&1 | head -6
    echo "--- gniazda:"; ls -la /var/run/docker.sock "$HOME/.docker/run/docker.sock" "$HOME/.colima/default/docker.sock" "$HOME/.orbstack/run/docker.sock" 2>&1 | cut -c1-160
    echo "--- procesy silnika:"; ps aux 2> /dev/null | grep -iE "com.docker|docker desktop|colima|limactl|orbstack|dockerd" | grep -v grep | awk '{print $2, $3 "%cpu", $4 "%mem", $11, $12}' | head -8
    echo "--- kontenery:"; docker ps -a --format '{{.Names}} {{.Status}}' 2>&1 | head -6
    if command -v pmset > /dev/null 2>&1; then
      echo "--- zasilanie i sen (ostatnie zdarzenia):"; pmset -g log 2> /dev/null | grep -E " Sleep  | Wake  |DarkWake|Entering Sleep|Wake from" | tail -6 | cut -c1-170
      echo "--- ustawienia snu:"; pmset -g 2> /dev/null | grep -E " sleep |displaysleep|powernap|standby " | tr -s ' ' | head -5
    fi
    command -v vm_stat > /dev/null 2>&1 && { echo "--- pamięć komputera:"; vm_stat 2> /dev/null | grep -E "Pages free|Pages active|Pageouts|Swapouts" | tr -s ' '; }
    for f in "$HOME/Library/Containers/com.docker.docker/Data/log/host/com.docker.backend.log" "$HOME/Library/Containers/com.docker.docker/Data/log/vm/console.log" "$HOME/.colima/_lima/colima/ha.stderr.log" "$HOME/.orbstack/log/vmgr.log"; do
      [ -f "$f" ] && { echo "--- koniec dziennika $f:"; tail -15 "$f" | cut -c1-220; }
    done
    echo
  } >> $DIAG 2>&1
}
{
  echo "data: $(date '+%Y-%m-%d %H:%M:%S')"
  echo "komputer: $(sysctl -n machdep.cpu.brand_string 2>/dev/null || uname -m), system $(uname -sr)"
  echo "docker: $(docker info --format '{{.NCPU}} rdzeni, {{.MemTotal}} B pamięci, {{.Architecture}}' 2>/dev/null)"
} | tee $OUT

echo "budowanie obrazu..." | tee -a $OUT
t0=$(now)
command -v caffeinate > /dev/null 2>&1 && caffeinate -i -w $$ &  # macOS: nie usypiaj komputera w trakcie testu
docker_state "przed budowaniem obrazu"
docker build -q -t terminarz . > /dev/null || { echo "BŁĄD: obraz się nie zbudował" | tee -a $OUT; exit 1; }
echo "obraz zbudowany w $(perl -e "printf '%.0f', $(now) - $t0") s; w środku: $(docker run --rm --entrypoint python terminarz -c 'import platform, ortools; print(platform.machine(), "ortools", ortools.__version__)')" | tee -a $OUT

if [ ! -d pakiet/pzpn2026/tests ]; then
  echo "pobieranie pakietu testów jury..." | tee -a $OUT
  curl -fsSL -o pakiet.zip https://hackathon-api.laczynaspilka.pl/pzpn2026-pakiet.zip && mkdir -p pakiet && unzip -q -o pakiet.zip -d pakiet \
    || { echo "BŁĄD: nie udało się pobrać pakietu; rozpakuj go ręcznie do pakiet/pzpn2026/" | tee -a $OUT; exit 1; }
fi
PKG="$PWD/pakiet/pzpn2026"
mkdir -p work

printf "\n%-9s %4s %5s  %-18s %-8s %9s %8s\n" test dr. limit status werdykt "1. plik" razem | tee -a $OUT
pass=0; total=0; worst=0
for input in $(ls "$PKG"/tests/*/*.input.json | sort); do
  name=$(basename "$input" .input.json); kind=$(basename "$(dirname "$input")")
  if [ $# -gt 0 ]; then
    keep=0; for want in "$@"; do [ "$want" = "$kind" ] || [ "$want" = "$name" ] && keep=1; done
    [ $keep = 1 ] || continue
  fi
  if ! docker info > /dev/null 2>&1; then
    docker_state "Docker przestał odpowiadać przed testem $name"
    echo "PRZERWANE przed testem $name: Docker nie odpowiada (docker info zwraca błąd). Szczegóły: $DIAG" | tee -a $OUT
    echo "Sprawdź, czy Docker Desktop działa i nie jest wstrzymany, a Mac nie zasnął; potem uruchom" | tee -a $OUT
    echo "ponownie same brakujące testy, np.: ./test_mac.sh K3 K4 K5 K6 K7 K8 L1 L2 L4 L5 base" | tee -a $OUT
    break
  fi
  teams=$(perl -MJSON::PP -e 'local $/; print scalar @{decode_json(<STDIN>)->{teams}}' < "$input")
  case "$kind" in K3|K4|K23) limit=20 ;; *) if [ "$teams" -le 8 ]; then limit=10; else limit=60; fi ;; esac
  d="$PWD/work/$name"; rm -rf "$d"; mkdir -p "$d"; chmod 777 "$d"; cp "$input" "$d/input.json"
  start=$(now)
  docker run --rm --name "tz_$name" --network=none --cpus=2 --memory=1g --pids-limit=128 --user 10000 --read-only \
    --tmpfs /tmp:size=64m -v "$d":/work terminarz --input /work/input.json --output /work/result.json 2> "$d/log.txt" &
  run=$!
  ( sleep $limit; docker kill "tz_$name" > /dev/null 2>&1 && echo killed > "$d/killed" ) &
  killer=$!
  diag "start $name (limit ${limit}s, $teams drużyn)"
  wait $run; rc=$?; elapsed=$(perl -e "printf '%.1f', $(now) - $start")
  kill $killer 2> /dev/null; wait $killer 2> /dev/null
  status=$(perl -MJSON::PP -e 'local $/; print decode_json(<STDIN>)->{status}' < "$d/result.json" 2> /dev/null || echo "BRAK PLIKU")
  first=$(grep -o "first answer written after [0-9.]* s" "$d/log.txt" | grep -o "[0-9.]* s" | head -1)
  docker run --rm --network=none --entrypoint python -v "$PKG":/p:ro -v "$d":/work:ro -w /p terminarz -m validator \
    --input /work/input.json --output /work/result.json --expected "/p/tests/$kind/$name.expected.json" > "$d/walidator.txt" 2>&1
  verdict=$(grep -o "verdict: [A-Z_]*" "$d/walidator.txt" | head -1 | sed 's/verdict: //')
  [ -f "$d/killed" ] && verdict="${verdict:-?} (zabity)"
  printf "%-9s %4s %5s  %-18s %-8s %9s %7ss\n" "$name" "$teams" "${limit}s" "$status" "${verdict:-?}" "${first:--}" "$elapsed" | tee -a $OUT
  diag "koniec $name: kod wyjścia docker run $rc, czas ${elapsed}s, status $status, werdykt ${verdict:-brak}$([ -f "$d/killed" ] && echo ", zabity po limicie")"
  if [ "${verdict:-}" != "PASS" ]; then  # pokaż od razu, co powiedział Docker albo walidator
    docker_state "test $name bez werdyktu PASS (kod wyjścia $rc)"
    echo "      log solvera: $(tail -1 "$d/log.txt" 2> /dev/null | cut -c1-160)" | tee -a $OUT
    echo "      walidator:   $(tail -1 "$d/walidator.txt" 2> /dev/null | cut -c1-160)" | tee -a $OUT
  fi
  total=$((total + 1)); [ "${verdict:-}" = "PASS" ] && pass=$((pass + 1))
  share=$(perl -e "printf '%.0f', 100 * $elapsed / $limit"); [ "$share" -gt "$worst" ] && worst=$share
done
printf "\nzaliczone przez walidator jury: %d / %d; najdłuższy test zajął %d%% swojego limitu\n" $pass $total $worst | tee -a $OUT
docker_state "po zakończeniu"
echo "pełne wyniki i logi solvera: katalog work/, tabela: $OUT, dziennik diagnostyczny: $DIAG"
