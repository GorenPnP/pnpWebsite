#! /bin/bash

BASEPATH_CONTAINER="/var/www"
BASEPATH_HOST="/home/debian/pnpWebsite"
DATE="$(date +%y-%m-%d)"
UPLOAD_PATH="https://nextcloud.vanessa-steinbruegge.de/remote.php/dav/files/backup_goren/Shared/Goren/$DATE"
NEXTCLOUD_AUTH=""

# move to base path on actual machine
cd $BASEPATH_HOST
mkdir -p ./backups/$DATE/media
curl -u $NEXTCLOUD_AUTH -X MKCOL $UPLOAD_PATH

docker build --tag 'do_backup' -f ./ppServer/Dockerfile.backup ./ppServer


# stop routing to ensure consistent backup data
docker container stop nginx

# do db backup
docker run \
    --name do_backup \
    --env-file ./.env.prod \
    --volumes-from django \
    --network=pnpwebsite_django_internal \
    do_backup
docker cp do_backup:$BASEPATH_CONTAINER/backups/. ./backups/$DATE/
docker rm do_backup

# re-enable routing, rest can be done in parallel
docker container start nginx


# remove all files (type f) by name, created longer than 30 days ago under ./backups
cutoff=$(date -d '30 days ago' +%y-%m-%d)
find "$BASEPATH_HOST/backups" -mindepth 1 -maxdepth 1 -type d -name '[0-9][0-9]-[0-9][0-9]-[0-9][0-9]' \
  | while read -r dir; do
      name=$(basename "$dir")
      [[ "$name" < "$cutoff" ]] && rm -rf -- "$dir"
    done


# upload backup to nextcloud
cd $BASEPATH_HOST/backups/$DATE

# rm empty media/ folder
rm -d media/

# upload db dump
PSQL_FILENAME=$(find ./*.psql.bin -maxdepth 1 -type f -iname "*.psql.bin" -exec basename {} \;)
curl -u $NEXTCLOUD_AUTH -T $PSQL_FILENAME "$UPLOAD_PATH/$PSQL_FILENAME"

# upload media in smaller chunks, assemble them later to circumvent upload size limit
set -euo pipefail

FILE="media.tar.gz"
CHUNK="50M"                      # keep below your per-request limit (Cloudflare free: <100M)

NC_USER="${NEXTCLOUD_AUTH%%:*}"
ROOT="${UPLOAD_PATH%%/remote.php/*}/remote.php/dav"
DEST="$UPLOAD_PATH/$FILE"
BASE="$ROOT/uploads/$NC_USER/upload-$(date +%s)-$$"

# 1. create the upload session
curl -fsS -u "$NEXTCLOUD_AUTH" -X MKCOL "$BASE" -H "Destination: $DEST"

# 2. split into a temp dir and upload each chunk
TMP=$(mktemp -d); trap 'rm -rf "$TMP"' EXIT
split -b "$CHUNK" -d -a 5 "$FILE" "$TMP/"

for c in "$TMP"/*; do
  echo "Uploading $(basename "$c")"
  curl -fsS -u "$NEXTCLOUD_AUTH" -T "$c" "$BASE/$(basename "$c")" \
    -H "Destination: $DEST" \
    -H "OC-Total-Length: $(stat -c %s "$FILE")"
done

# 3. assemble on the server
curl -fsS -u "$NEXTCLOUD_AUTH" -X MOVE "$BASE/.file" \
  -H "Destination: $DEST" \
  -H "OC-Total-Length: $(stat -c %s "$FILE")"
