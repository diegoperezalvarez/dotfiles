# wsl things, only required for my work machine
cdw() { local d=`wslpath "$1"`; cd "$d"; }
alias beep="powershell.exe '[console]::beep(261.6,700)'"
alias bods-proj="cd ~/Testing/BODS/ && pwd"

# Scripts
alias agg_to_gpkg="~/.scripts/agg_to_gpkg.py"
alias create_map="~/.scripts/create_map.py"
alias gtfsrt_polars_extract="~/.scripts/gtfsrt_polars_extract.py"
alias gis_layer_inventory="~/.scripts/gis_layer_inventory.py"
alias kepler_trips="~/.scripts/kepler_trips.py"
alias osmium_scrape="~/.scripts/osmium/osmium_scrape.py"
alias restrict_gtfs="~/.scripts/restrict_gtfs.py"

# Notebooks
alias jpnb="jupyter notebook"
alias nohup-jpnb="nohup jupyter notebook > /tmp/jpnb.log 2>&1 &"
alias ipynb-clean="jupyter nbconvert --clear-output --inplace *ipynb"
alias nohup-marimo="nohup marimo edit > /tmp/marimo.log 2>&1 &"

# General
alias ls='ls --color=auto'
alias grep='grep --color=auto'
alias la='ls -alh'
watchLog() {
  # Watch a logfile
  watch -n3 "tail -n30 /tmp/$1.log"
}
catLog() {
  # cat a logfile for grep
  cat "/tmp/$1.log"
}
qnotes() {  # Query your notes for something
    grep --color=auto "$@" ~/.notes.md
}
alias rem="sudo mount -a"
alias ka='kill $(jobs -p)'
alias git-pull-all="find . -mindepth 1 -maxdepth 1 -type d -print -exec git -C {} pull \;"
# alias dockerStart="sudo echo 'Enter Permissions: '; sudo dockerd > ~/.dockerd.log 2>&1 &"
# alias dockerCVAT="(cd ~/GitHub/cvat; sudo docker exec -it cvat_server > ~/.CVAT.log 2>&1) &"
alias dockerStart="sudo dockerd > /tmp/dockerd.log 2>&1 &"

# Other aliases
[ -f ~/.aws/.bash_aliases ] && . ~/.aws/.bash_aliases
