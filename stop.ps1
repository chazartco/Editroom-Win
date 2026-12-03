# Stops Editroom (and its own Ollama container, if it started one). Your projects, models and exports stay.
Set-Location $PSScriptRoot
docker compose down
