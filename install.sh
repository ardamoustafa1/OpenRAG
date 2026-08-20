#!/usr/bin/env bash
set -e

# Colors for terminal output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

echo -e "${BLUE}"
cat << "EOF"
  ____                   RAG   
 / __ \____  ___  ____  / __ \ 
/ / / / __ \/ _ \/ __ \/ /_/ / 
\ \_/ / /_/ /  __/ / / / _, _/  
 \____/ .___/\___/_/ /_/_/ |_|   
     /_/                        
EOF
echo -e "${NC}"
echo -e "${GREEN}Welcome to the OpenRAG Installer!${NC}\n"

# 1. Check prerequisites
echo -e "${YELLOW}Checking prerequisites...${NC}"
command -v git >/dev/null 2>&1 || { echo -e "${RED}Error: git is required but not installed. Aborting.${NC}"; exit 1; }
command -v docker >/dev/null 2>&1 || { echo -e "${RED}Error: docker is required but not installed. Aborting.${NC}"; exit 1; }
echo -e "${GREEN}Prerequisites met!${NC}\n"

# 2. Clone repository
if [ -d "OpenRAG" ]; then
    echo -e "${YELLOW}OpenRAG directory already exists. Entering directory...${NC}"
    cd OpenRAG
else
    echo -e "${YELLOW}Cloning OpenRAG repository...${NC}"
    git clone https://github.com/ardamoustafa1/OpenRAG.git
    cd OpenRAG
fi

# 3. Setup environment variables
echo -e "\n${YELLOW}Setting up environment variables...${NC}"

# --- secret generation helpers -------------------------------------------
# rand_hex <bytes>  ->  hex string of that many random bytes
rand_hex() {
    if command -v openssl >/dev/null 2>&1; then
        openssl rand -hex "$1"
    elif command -v python3 >/dev/null 2>&1; then
        python3 -c "import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))" "$1"
    else
        echo -e "${RED}Error: neither openssl nor python3 is available to generate secrets.${NC}" >&2
        exit 1
    fi
}

# set_env KEY VALUE — replace KEY=... in .env, appending it if absent.
# Handles commented-out defaults (`# KEY=...`) too, and is safe for values
# containing /, &, $ because it does the substitution in python, not sed.
set_env() {
    KEY="$1" VALUE="$2" python3 - "$ENV_FILE" <<'PY'
import os, re, sys

path = sys.argv[1]
key = os.environ["KEY"]
value = os.environ["VALUE"]

with open(path) as fh:
    lines = fh.read().splitlines()

pattern = re.compile(rf"^\s*#?\s*{re.escape(key)}=")
replaced = False
for i, line in enumerate(lines):
    if pattern.match(line):
        lines[i] = f"{key}={value}"
        replaced = True
        break
if not replaced:
    lines.append(f"{key}={value}")

with open(path, "w") as fh:
    fh.write("\n".join(lines) + "\n")
PY
}

# get_env KEY — read a value back out of .env (empty if unset)
get_env() {
    KEY="$1" python3 - "$ENV_FILE" <<'PY'
import os, re, sys

path = sys.argv[1]
key = os.environ["KEY"]
pattern = re.compile(rf"^\s*{re.escape(key)}=(.*)$")
for line in open(path):
    m = pattern.match(line)
    if m:
        print(m.group(1).strip())
        break
PY
}

ENV_FILE=".env"

if [ -f "$ENV_FILE" ]; then
    echo -e "${GREEN}.env file already exists. Skipping environment setup.${NC}"
else
    if [ ! -f .env.example ]; then
        echo -e "${RED}Error: .env.example not found.${NC}"
        exit 1
    fi

    cp .env.example "$ENV_FILE"
    echo -e "${GREEN}Created .env from .env.example${NC}"

    echo -e "${YELLOW}Generating secrets...${NC}"

    # --- Application secrets (read by the FastAPI backend) ---------------
    # ENCRYPTION_KEY must differ from SECRET_KEY — the backend refuses to
    # start if they are equal (different blast radii, different rotation).
    set_env SECRET_KEY          "$(rand_hex 32)"
    set_env ENCRYPTION_KEY      "$(rand_hex 32)"

    # --- PostgreSQL -------------------------------------------------------
    POSTGRES_PW="$(rand_hex 16)"
    POSTGRES_USER_VALUE="$(get_env POSTGRES_USER)"
    POSTGRES_DB_VALUE="$(get_env POSTGRES_DB)"
    set_env POSTGRES_PASSWORD "$POSTGRES_PW"
    # Keep DATABASE_URL consistent with the password we just generated,
    # otherwise the backend authenticates against Postgres with the
    # placeholder from .env.example and fails at startup.
    set_env DATABASE_URL \
        "postgresql+asyncpg://${POSTGRES_USER_VALUE:-postgres}:${POSTGRES_PW}@postgres:5432/${POSTGRES_DB_VALUE:-rag_db}"

    # --- MinIO ------------------------------------------------------------
    # docker-compose.yml requires MINIO_ROOT_PASSWORD and MINIO_SECRET_KEY,
    # and the backend authenticates with the root credentials, so both names
    # must carry the SAME value.
    MINIO_PW="$(rand_hex 20)"
    set_env MINIO_ROOT_PASSWORD "$MINIO_PW"
    set_env MINIO_SECRET_KEY    "$MINIO_PW"

    # --- Grafana ----------------------------------------------------------
    GRAFANA_PW="$(rand_hex 12)"
    set_env GRAFANA_ADMIN_PASSWORD "$GRAFANA_PW"

    # --- Langfuse ---------------------------------------------------------
    set_env LANGFUSE_NEXTAUTH_SECRET "$(rand_hex 32)"
    set_env LANGFUSE_SALT            "$(rand_hex 32)"
    set_env LANGFUSE_DB_PASSWORD     "$(rand_hex 16)"
    # docker-compose.yml hard-requires the API keypair (litellm + celery
    # worker both fail to start without it). Bootstrap with generated values
    # so the stack comes up; replace them with the real project keys from
    # http://langfuse.localhost once you have created a project there.
    set_env LANGFUSE_PUBLIC_KEY "pk-lf-$(rand_hex 16)"
    set_env LANGFUSE_SECRET_KEY "sk-lf-$(rand_hex 16)"

    # --- Traefik dashboard basic auth ------------------------------------
    # Docker Compose interpolates $ in env files, so every $ in the bcrypt /
    # apr1 hash must be doubled.
    TRAEFIK_PW="$(rand_hex 12)"
    if command -v htpasswd >/dev/null 2>&1; then
        TRAEFIK_HASH="$(htpasswd -nbB admin "$TRAEFIK_PW")"
    elif command -v openssl >/dev/null 2>&1; then
        TRAEFIK_HASH="admin:$(openssl passwd -apr1 "$TRAEFIK_PW")"
    else
        TRAEFIK_HASH=""
    fi
    if [ -n "$TRAEFIK_HASH" ]; then
        TRAEFIK_ESCAPED="$(printf '%s' "$TRAEFIK_HASH" | sed 's/\$/$$/g')"
        set_env TRAEFIK_DASHBOARD_CREDENTIALS "$TRAEFIK_ESCAPED"
    else
        echo -e "${YELLOW}Warning: could not hash the Traefik dashboard password (no htpasswd/openssl).${NC}"
        echo -e "${YELLOW}         Set TRAEFIK_DASHBOARD_CREDENTIALS in .env manually.${NC}"
        TRAEFIK_PW=""
    fi

    # --- Flower (Celery monitoring) basic auth ---------------------------
    FLOWER_PW="$(rand_hex 12)"
    set_env FLOWER_BASIC_AUTH "admin:${FLOWER_PW}"

    # --- Initial application admin ---------------------------------------
    ADMIN_PW="$(rand_hex 12)"
    set_env INITIAL_ADMIN_PASSWORD "$ADMIN_PW"

    rm -f .env.bak

    echo -e "${GREEN}Generated: SECRET_KEY, ENCRYPTION_KEY, POSTGRES_PASSWORD, DATABASE_URL,"
    echo -e "           MINIO_ROOT_PASSWORD/MINIO_SECRET_KEY, GRAFANA_ADMIN_PASSWORD,"
    echo -e "           LANGFUSE_NEXTAUTH_SECRET, LANGFUSE_SALT, LANGFUSE_DB_PASSWORD,"
    echo -e "           LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY, TRAEFIK_DASHBOARD_CREDENTIALS,"
    echo -e "           FLOWER_BASIC_AUTH, INITIAL_ADMIN_PASSWORD.${NC}"
fi

# 4. Start services
echo -e "\n${YELLOW}Starting OpenRAG stack... (This may take a few minutes to download images)${NC}"
# Use make if available, otherwise fallback to docker compose
if command -v make >/dev/null 2>&1 && grep -q "^up:" Makefile 2>/dev/null; then
    make up
else
    docker compose up -d
fi

echo -e "\n${YELLOW}Waiting for database to be ready...${NC}"
# Wait for postgres container to report healthy
until docker compose ps postgres | grep -q "healthy"; do
    printf "."
    sleep 2
done
echo -e "\n${GREEN}Database is ready!${NC}"

echo -e "\n${YELLOW}Running database migrations...${NC}"
docker compose exec -T backend alembic upgrade head

echo -e "\n${GREEN}==============================================${NC}"
echo -e "${GREEN}OpenRAG successfully deployed!${NC}"
echo -e "${GREEN}==============================================${NC}"
echo -e "Access your application at:"
echo -e "  Frontend UI : ${BLUE}http://localhost:3000${NC}"
echo -e "  Traefik     : ${BLUE}http://localhost:8080${NC}"
echo -e ""

# Always read the admin password back out of the .env that is actually in
# effect — on a re-run over an existing .env, ADMIN_PW is not set in this
# shell, and printing a hardcoded fallback would be worse than useless.
ADMIN_PW_EFFECTIVE="$(get_env INITIAL_ADMIN_PASSWORD)"
if [ -z "$ADMIN_PW_EFFECTIVE" ]; then
    echo -e "${RED}Error: INITIAL_ADMIN_PASSWORD is not set in .env.${NC}"
    echo -e "${RED}       The stack is running, but no initial admin credential was provisioned.${NC}"
    echo -e "${RED}       Set INITIAL_ADMIN_PASSWORD in .env and re-run the bootstrap, e.g.:${NC}"
    echo -e "${RED}         echo \"INITIAL_ADMIN_PASSWORD=\$(openssl rand -hex 12)\" >> .env${NC}"
    echo -e "${RED}         docker compose up -d --force-recreate backend${NC}"
    exit 1
fi

echo -e "Default Super Admin Account:"
echo -e "  Email    : ${YELLOW}admin@openrag.local${NC}"
echo -e "  Password : ${YELLOW}${ADMIN_PW_EFFECTIVE}${NC}"
echo -e "  *(Please change this immediately after logging in)*"

if [ -n "${TRAEFIK_PW:-}" ]; then
    echo -e ""
    echo -e "Traefik dashboard  : ${YELLOW}admin / ${TRAEFIK_PW}${NC}"
fi
if [ -n "${GRAFANA_PW:-}" ]; then
    echo -e "Grafana admin      : ${YELLOW}admin / ${GRAFANA_PW}${NC}"
fi
if [ -n "${FLOWER_PW:-}" ]; then
    echo -e "Flower (Celery)    : ${YELLOW}admin / ${FLOWER_PW}${NC}"
fi
echo -e ""
echo -e "${YELLOW}Note:${NC} LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY were bootstrapped with"
echo -e "      generated values so the stack could start. Create a project at"
echo -e "      ${BLUE}http://langfuse.localhost${NC} and replace them in .env for real tracing."
echo -e "\nEnjoy private, enterprise-grade AI!"
