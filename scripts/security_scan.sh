#!/usr/bin/env bash
# security_scan.sh — varredura automatizada de segurança para o NoTimeToRelax.
# Rode a partir da raiz do repositório: bash scripts/security_scan.sh
#
# Cada ferramenta é opcional: se não estiver instalada, o script avisa e
# continua (nunca instala nada globalmente sem perguntar). Nada aqui roda
# contra servidores remotos — só análise estática do código local.

set -uo pipefail

TS="$(date +%Y%m%d-%H%M%S)"
OUT="security-scan-output/$TS"
mkdir -p "$OUT"

echo "==> Saída desta varredura em: $OUT"
echo

have() { command -v "$1" >/dev/null 2>&1; }

section() {
  echo
  echo "──────────────────────────────────────────────"
  echo "$1"
  echo "──────────────────────────────────────────────"
}

# ── 1. Auditoria de dependências ────────────────────────────────────────────
section "1/5 — Auditoria de dependências (pip-audit)"
if have pip-audit; then
  pip-audit -r requirements.txt | tee "$OUT/pip-audit.txt"
else
  echo "[aviso] pip-audit não encontrado. Instale com:"
  echo "        pip install --user pip-audit"
  echo "        (ou rode dentro do venv do projeto)"
fi

# ── 2. SAST — Bandit ─────────────────────────────────────────────────────────
section "2/5 — Análise estática Python (bandit)"
if have bandit; then
  bandit -r . \
    -x "./venv,./.venv,./tests,./security-scan-output" \
    -f txt | tee "$OUT/bandit.txt"
else
  echo "[aviso] bandit não encontrado. Instale com:"
  echo "        pip install --user bandit"
fi

# ── 3. Regras de segurança do ruff (equivalentes a bandit, mais rápido) ─────
section "3/5 — Regras de segurança (ruff --select S)"
if have ruff; then
  ruff check --select S . | tee "$OUT/ruff-security.txt"
else
  echo "[aviso] ruff não encontrado. Instale com:"
  echo "        pip install --user ruff"
fi

# ── 4. Varredura de segredos ─────────────────────────────────────────────────
section "4/5 — Varredura de segredos"
if have gitleaks; then
  gitleaks detect --source . --report-path "$OUT/gitleaks.json" --no-banner || true
  echo "Relatório completo em $OUT/gitleaks.json"
else
  echo "[aviso] gitleaks não encontrado (recomendado: https://github.com/gitleaks/gitleaks)."
  echo "        Rodando fallback simples com grep no histórico e working tree..."
  {
    echo "# Fallback grep — padrões comuns de segredo"
    grep -rnE "AKIA[0-9A-Z]{16}|-----BEGIN (RSA|EC|OPENSSH) PRIVATE KEY-----|postgres(ql)?://[^ ]*:[^ ]*@|SESSION_SECRET\s*=\s*['\"][^'\"]+['\"]|GOOGLE_CLIENT_SECRET\s*=\s*['\"][^'\"]+['\"]" \
      --include="*.py" --include="*.env*" --include="*.yaml" --include="*.yml" --include="*.json" \
      . 2>/dev/null | grep -v "security-scan-output" || echo "(nenhum padrão óbvio encontrado no working tree)"
    echo
    echo "# Verificando também o histórico do git para .env commitado:"
    git log --all --full-history -- .env 2>/dev/null || echo "(sem histórico de .env — ok)"
  } | tee "$OUT/secrets-fallback.txt"
fi

# ── 5. Semgrep (regras comunitárias, se disponível) ─────────────────────────
section "5/5 — Semgrep (regras comunitárias Python/segurança)"
if have semgrep; then
  semgrep --config "p/python" --config "p/security-audit" --error --json \
    -o "$OUT/semgrep.json" . || true
  semgrep --config "p/python" --config "p/security-audit" . | tee "$OUT/semgrep.txt"
else
  echo "[aviso] semgrep não encontrado. Instale com:"
  echo "        pip install --user semgrep"
fi

echo
echo "==> Varredura automatizada concluída. Revise manualmente:"
echo "    - $OUT/"
echo "    - .opencode/skills/security-audit-notimetorelax/references/findings-conhecidos.md"
echo "    - .opencode/skills/security-audit-notimetorelax/references/checklist-asvs.md"
