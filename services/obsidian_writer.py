"""
services/obsidian_writer.py
Integração máxima JARVIS → Obsidian para crescimento de conhecimento.
"""
import datetime
import logging
import re
from pathlib import Path

logger = logging.getLogger(__name__)

VAULT       = Path(r"C:\Users\joaoa\OneDrive\cyber")
JARVIS_DIR  = VAULT / "JARVIS"
SCANS_DIR   = JARVIS_DIR / "Scans"
DEVICES_DIR = JARVIS_DIR / "Dispositivos"
EVENTS_DIR  = JARVIS_DIR / "Eventos"
BRAIN_DIR   = JARVIS_DIR / "Brain"
DAILY_DIR   = JARVIS_DIR / "Diario"
CVES_DIR    = JARVIS_DIR / "CVEs"

ALL_DIRS = (SCANS_DIR, DEVICES_DIR, EVENTS_DIR, BRAIN_DIR, DAILY_DIR, CVES_DIR)


class ObsidianWriter:
    def __init__(self):
        try:
            for d in ALL_DIRS:
                d.mkdir(parents=True, exist_ok=True)
            self._ready = True
        except Exception as e:
            logger.error(f"ObsidianWriter init: {e}")
            self._ready = False

    @property
    def ready(self) -> bool:
        return self._ready

    # ── Nota Brain estruturada ────────────────────────────────────────────────

    def write_brain_note(self, title: str, content: str) -> str:
        """
        Salva nota Second Brain com: frontmatter Dataview, auto-links,
        e atualiza o índice de conhecimento.
        """
        if not self._ready:
            return f"Obsidian indisponível, senhor."
        try:
            safe_title = re.sub(r'[\\/*?:"<>|]', "", title)
            note_path  = BRAIN_DIR / f"{safe_title}.md"
            now_str    = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")

            # Aplica auto-links ao conteúdo
            linked_content = self._apply_auto_links(content)

            frontmatter = (
                f"---\n"
                f"titulo: {title}\n"
                f"criado: {now_str}\n"
                f"tipo: brain\n"
                f"tags: brain conhecimento JARVIS\n"
                f"---\n\n"
            )
            note_path.write_text(frontmatter + linked_content + "\n", encoding="utf-8")
            self._update_knowledge_index()
            return f"Second Brain: '[[Brain/{safe_title}]]' salvo, senhor."
        except Exception as e:
            logger.error(f"write_brain_note: {e}")
            return f"Erro ao salvar no Brain: {e}"

    # ── Nota Diária ───────────────────────────────────────────────────────────

    def write_daily_note(self, hosts: list = None):
        """Gera/atualiza a nota diária — centro de tudo que aconteceu hoje."""
        if not self._ready:
            return
        try:
            today  = datetime.date.today().isoformat()
            now    = datetime.datetime.now().strftime("%H:%M")
            note   = DAILY_DIR / f"{today}.md"

            risky  = [h for h in (hosts or []) if self._has_risk(h)]

            lines = [
                f"---\n",
                f"data: {today}\n",
                f"tipo: diario\n",
                f"tags: diario JARVIS\n",
                f"---\n\n",
                f"# 📅 Diário — {today}\n\n",
                f"> Última atualização: {now}\n\n",
            ]

            # Rede
            if hosts:
                lines += [
                    f"## 🌐 Rede\n\n",
                    f"- **{len(hosts)}** dispositivos ativos / **{len(risky)}** com risco\n",
                ]
                if risky:
                    lines.append("\n### ⚠️ Atenção\n\n")
                    for h in risky:
                        risks = [r for r in (h.risks or []) if "Nenhum" not in r]
                        lines.append(f"- [[Dispositivos/{h.ip}]] — {', '.join(risks)}\n")
                lines.append("\n")

            # Conhecimento adicionado hoje (Brain notes)
            today_brain = [
                f for f in BRAIN_DIR.glob("*.md")
                if f.stem != "INDEX" and self._modified_today(f)
            ]
            if today_brain:
                lines += [f"## 🧠 Conhecimento Adicionado\n\n"]
                for f in today_brain:
                    lines.append(f"- [[Brain/{f.stem}]]\n")
                lines.append("\n")

            # CVEs descobertos hoje
            today_cves = [f for f in CVES_DIR.glob("*.md") if self._modified_today(f)]
            if today_cves:
                lines += [f"## 🔴 CVEs Descobertos\n\n"]
                for f in today_cves:
                    lines.append(f"- [[CVEs/{f.stem}]]\n")
                lines.append("\n")

            # Eventos do dia (embed)
            if (EVENTS_DIR / f"{today}.md").exists():
                lines += [f"## 📋 Eventos\n\n![[Eventos/{today}]]\n\n"]

            # Chat do dia (embed)
            if (JARVIS_DIR / f"Chat-{today}.md").exists():
                lines += [f"## 💬 Conversas\n\n![[Chat-{today}]]\n\n"]

            lines += [f"\n---\n*[[Brain/INDEX]] | Gerado pelo JARVIS CYBER*\n"]
            note.write_text("".join(lines), encoding="utf-8")
        except Exception as e:
            logger.error(f"write_daily_note: {e}")

    # ── Revisão semanal ───────────────────────────────────────────────────────

    def write_weekly_review(self):
        """Gera revisão semanal. Chame quando hoje for segunda-feira."""
        if not self._ready:
            return
        try:
            today    = datetime.date.today()
            week_ago = today - datetime.timedelta(days=7)
            week_num = today.isocalendar()[1]
            note     = DAILY_DIR / f"Revisao-Semana-{week_num}.md"
            if note.exists():
                return  # já gerada esta semana

            ts_week_ago = week_ago.toordinal() * 86400

            brain_week = [
                f for f in BRAIN_DIR.glob("*.md")
                if f.stem != "INDEX" and f.stat().st_mtime > ts_week_ago
            ]
            cve_week = [
                f for f in CVES_DIR.glob("*.md")
                if f.stat().st_mtime > ts_week_ago
            ]

            content = (
                f"---\n"
                f"semana: {week_num}\n"
                f"periodo: {week_ago.isoformat()} → {today.isoformat()}\n"
                f"tipo: revisao\n"
                f"tags: revisao semanal JARVIS\n"
                f"---\n\n"
                f"# 📊 Revisão Semanal — Semana {week_num}\n\n"
                f"**Período:** {week_ago.isoformat()} → {today.isoformat()}\n\n"
                f"## 🧠 Conhecimento Acumulado ({len(brain_week)} notas)\n\n"
            )
            for f in brain_week:
                content += f"- [[Brain/{f.stem}]]\n"
            if not brain_week:
                content += "- Nenhuma nota nova esta semana\n"

            content += f"\n## 🔴 Vulnerabilidades ({len(cve_week)} CVEs)\n\n"
            for f in cve_week:
                content += f"- [[CVEs/{f.stem}]]\n"
            if not cve_week:
                content += "- Nenhuma CVE nova esta semana ✅\n"

            content += (
                f"\n## ✅ Tarefas de Revisão\n\n"
                f"- [ ] Reler as notas Brain desta semana\n"
                f"- [ ] Verificar se os CVEs foram mitigados\n"
                f"- [ ] Adicionar conexões [[wiki]] entre notas relacionadas\n"
                f"- [ ] Atualizar [[Brain/INDEX]]\n\n"
                f"---\n*[[Brain/INDEX]] | Gerado pelo JARVIS*\n"
            )
            note.write_text(content, encoding="utf-8")
            logger.info(f"Revisão semanal criada: Semana {week_num}")
        except Exception as e:
            logger.error(f"write_weekly_review: {e}")

    # ── Notas de CVE ──────────────────────────────────────────────────────────

    def write_cve_note(self, cve_id: str, service: str, description: str,
                       score=None, severity: str = "", host_ip: str = ""):
        """Cria nota Brain para um CVE. Se já existe, apenas registra o host."""
        if not self._ready or not cve_id:
            return
        try:
            note = CVES_DIR / f"{cve_id}.md"
            today = datetime.date.today().isoformat()

            if note.exists():
                content = note.read_text(encoding="utf-8")
                if host_ip and f"[[Dispositivos/{host_ip}]]" not in content:
                    with open(note, "a", encoding="utf-8") as f:
                        f.write(f"- Detectado em [[Dispositivos/{host_ip}]] — {today}\n")
                return

            score_str  = str(score) if score is not None else "N/A"
            sev_upper  = severity.upper() if severity else "DESCONHECIDA"
            sev_icon   = {"CRITICAL": "🔴", "HIGH": "🟠", "MEDIUM": "🟡", "LOW": "🟢"}.get(sev_upper, "⚪")
            nvd_url    = f"https://nvd.nist.gov/vuln/detail/{cve_id}"
            svc_clean  = service.split("/")[-1] if "/" in service else service

            content = (
                f"---\n"
                f"id: {cve_id}\n"
                f"servico: {service}\n"
                f"score: {score_str}\n"
                f"severidade: {sev_upper}\n"
                f"descoberto: {today}\n"
                f"tags: cve segurança vulnerabilidade {svc_clean} JARVIS\n"
                f"---\n\n"
                f"# {sev_icon} {cve_id}\n\n"
                f"## 📌 O que é\n\n"
                f"Vulnerabilidade no serviço **{service}**.\n\n"
                f"{description or '_Descrição não disponível._'}\n\n"
                f"## ⚙️ Detalhes Técnicos\n\n"
                f"| Campo | Valor |\n|---|---|\n"
                f"| **CVE ID** | `{cve_id}` |\n"
                f"| **Serviço** | {service} |\n"
                f"| **Score CVSS** | {score_str} |\n"
                f"| **Severidade** | {sev_icon} {sev_upper} |\n"
                f"| **NVD** | [{cve_id}]({nvd_url}) |\n\n"
                f"## 🚨 Mitigação\n\n"
                f"- Verificar se `{svc_clean}` está atualizado\n"
                f"- Consultar patches no [NVD]({nvd_url})\n"
                f"- Considerar desabilitar se não utilizado\n\n"
                f"## 🔗 Conexões\n\n"
                f"[[Vulnerabilidades]]\n"
                f"[[{svc_clean}]]\n\n"
                f"## 📍 Detectado em\n\n"
            )
            if host_ip:
                content += f"- [[Dispositivos/{host_ip}]] — {today}\n"

            note.write_text(content, encoding="utf-8")
            self._update_knowledge_index()
        except Exception as e:
            logger.error(f"write_cve_note {cve_id}: {e}")

    # ── Índice de conhecimento ────────────────────────────────────────────────

    def _update_knowledge_index(self):
        """Reconstrói Brain/INDEX.md com todas as notas + bloco Dataview."""
        try:
            today       = datetime.date.today().isoformat()
            brain_notes = sorted(BRAIN_DIR.glob("*.md"), key=lambda f: f.stem)
            cve_notes   = sorted(CVES_DIR.glob("*.md"),  key=lambda f: f.stem)
            brain_notes = [f for f in brain_notes if f.stem != "INDEX"]

            lines = [
                f"---\ntipo: index\ntags: index brain JARVIS\n---\n\n",
                f"# 🗺️ Mapa de Conhecimento\n\n",
                f"> {len(brain_notes)} notas Brain | {len(cve_notes)} CVEs | {today}\n\n",
                f"## 🧠 Conhecimento\n\n",
            ]
            for f in brain_notes:
                lines.append(f"- [[Brain/{f.stem}]]\n")

            lines += [f"\n## 🔴 CVEs Documentados\n\n"]
            for f in cve_notes:
                lines.append(f"- [[CVEs/{f.stem}]]\n")
            if not cve_notes:
                lines.append("- Nenhum CVE registrado ainda\n")

            # Bloco Dataview para quem tem o plugin instalado
            lines += [
                f"\n## 📊 Adicionados Recentemente\n\n",
                f"```dataview\n",
                f"TABLE criado AS \"Criado\", tags AS \"Tags\"\n",
                f"FROM \"JARVIS/Brain\" OR \"JARVIS/CVEs\"\n",
                f"SORT file.mtime DESC\nLIMIT 10\n",
                f"```\n\n",
                f"---\n*[[Diario/{today}]] | Última build: {today}*\n",
            ]
            (BRAIN_DIR / "INDEX.md").write_text("".join(lines), encoding="utf-8")
        except Exception as e:
            logger.error(f"_update_knowledge_index: {e}")

    # ── Auto-link ─────────────────────────────────────────────────────────────

    def _apply_auto_links(self, content: str) -> str:
        """Detecta títulos de notas existentes e adiciona [[wiki links]]."""
        try:
            existing = {}
            for f in BRAIN_DIR.glob("*.md"):
                if f.stem != "INDEX":
                    existing[f.stem.lower()] = f"Brain/{f.stem}"
            for f in CVES_DIR.glob("*.md"):
                existing[f.stem.lower()] = f"CVEs/{f.stem}"

            for key, path in sorted(existing.items(), key=lambda x: -len(x[0])):
                title = path.split("/")[-1]
                pattern = rf'(?<!\[)(?<!\[\[)\b{re.escape(title)}\b(?!\]\])'
                if re.search(pattern, content):
                    content = re.sub(pattern, f"[[{path}]]", content, count=1)
        except Exception as e:
            logger.debug(f"auto_links: {e}")
        return content

    # ── Scan de rede ──────────────────────────────────────────────────────────

    def write_scan(self, hosts: list):
        if not self._ready:
            return
        try:
            today = datetime.date.today().isoformat()
            now   = datetime.datetime.now().strftime("%H:%M:%S")
            self._write_daily_scan(hosts, today, now)
            for h in hosts:
                self._write_device(h, today, now)
            # Auto-cria notas de CVE para cada vulnerabilidade encontrada
            for h in hosts:
                for svc_key, cvelist in (getattr(h, "cves", {}) or {}).items():
                    for cve in cvelist:
                        self.write_cve_note(
                            cve_id=cve["id"],
                            service=svc_key,
                            description=cve.get("desc", ""),
                            score=cve.get("score"),
                            severity=cve.get("severity", ""),
                            host_ip=h.ip,
                        )
        except Exception as e:
            logger.error(f"Obsidian write_scan: {e}")

    def _write_daily_scan(self, hosts: list, today: str, now: str):
        note  = SCANS_DIR / f"{today}.md"
        risky = [h for h in hosts if self._has_risk(h)]

        lines = [
            f"---\ndata: {today}\ntipo: scan\ntags: scan rede JARVIS\n---\n\n",
            f"# 🖥️ Scan de Rede — {today}\n\n",
            f"**Último scan:** {now} | **Total:** {len(hosts)} | **Com risco:** {len(risky)}\n\n",
        ]
        if risky:
            lines.append("## ⚠️ Com Risco\n\n")
            for h in risky:
                risks = [r for r in (h.risks or []) if "Nenhum" not in r]
                geo   = getattr(h, "geo", {})
                loc   = f"{geo.get('city', '')} {geo.get('country', '')}".strip()
                lines.append(f"- [[Dispositivos/{h.ip}]] ({h.vendor}{' — ' + loc if loc else ''}) — {', '.join(risks)}\n")
            lines.append("\n")

        lines.append("## ✅ Normais\n\n")
        for h in [x for x in hosts if not self._has_risk(x)]:
            geo = getattr(h, "geo", {})
            loc = f"{geo.get('city', '')} {geo.get('country', '')}".strip()
            lines.append(f"- [[Dispositivos/{h.ip}]] — {h.vendor}{' — ' + loc if loc else ''}\n")

        lines.append(f"\n---\n*JARVIS CYBER — {now}*\n")
        note.write_text("".join(lines), encoding="utf-8")

    def _write_device(self, host, today: str, now: str):
        note   = DEVICES_DIR / f"{host.ip}.md"
        risks  = [r for r in (host.risks or []) if "Nenhum" not in r]
        ports  = host.ports or []
        has_risk = bool(risks)

        history_block = ""
        if note.exists():
            old = note.read_text(encoding="utf-8")
            marker = "## Histórico"
            if marker in old:
                history_block = old[old.index(marker):]

        ports_md = "".join(f"- `{p}/tcp` — {s}\n" for p, s in ports) or "- Nenhuma\n"
        risks_md = "".join(f"- ⚠️ {r}\n" for r in risks) or "- Nenhum risco crítico\n"

        geo      = getattr(host, "geo", {})
        abuse    = getattr(host, "abuse", {})
        shodan   = getattr(host, "shodan", {})
        hostname = getattr(host, "hostname", "")
        cves_map = getattr(host, "cves", {})

        # Frontmatter Dataview-friendly
        fm = (
            f"---\n"
            f"ip: {host.ip}\n"
            f"mac: \"{host.mac}\"\n"
            f"vendor: \"{host.vendor}\"\n"
            f"status: {'risco' if has_risk else 'normal'}\n"
            f"ultimo_scan: {today}\n"
            f"tags: dispositivo {'risco' if has_risk else 'normal'} JARVIS\n"
            f"---\n\n"
        )

        # Tabela de informações
        info_rows = (
            f"| **IP** | `{host.ip}` |\n"
            f"| **MAC** | `{host.mac}` |\n"
            f"| **Fabricante** | {host.vendor} |\n"
            f"| **Status** | {'⚠️ RISCO' if has_risk else '✅ Normal'} |\n"
            f"| **Último scan** | {today} {now} |\n"
        )
        if hostname:
            info_rows += f"| **Hostname** | `{hostname}` |\n"
        if geo:
            loc = f"{geo.get('city', '')} {geo.get('country', '')}".strip()
            if loc:
                info_rows += f"| **Localização** | {loc} |\n"
            if geo.get("isp"):
                info_rows += f"| **ISP** | {geo['isp']} |\n"
            if geo.get("asn"):
                info_rows += f"| **ASN** | {geo['asn']} |\n"
        if abuse:
            tor = "⚠️ SIM" if abuse.get("is_tor") else "não"
            info_rows += f"| **AbuseIPDB** | Score {abuse.get('score', 0)}/100 — Tor: {tor} |\n"
        if shodan and shodan.get("ports"):
            info_rows += f"| **Shodan** | {', '.join(str(p) for p in shodan['ports'][:8])} |\n"

        # Seção de CVEs
        cves_section = ""
        if cves_map:
            cves_section = "\n## 🔴 CVEs Detectados\n\n"
            for svc_key, cvelist in cves_map.items():
                cves_section += f"**{svc_key}**\n"
                for cve in cvelist:
                    sev  = f" **{cve['severity']}**" if cve.get("severity") else ""
                    scr  = f" — {cve['score']}" if cve.get("score") else ""
                    cves_section += f"- [[CVEs/{cve['id']}]]{sev}{scr}\n"
                    if cve.get("desc"):
                        cves_section += f"  > {cve['desc'][:140]}\n"
            cves_section += "\n"

        content = (
            fm +
            f"# {host.ip}\n\n"
            f"## Informações\n| Campo | Valor |\n|---|---|\n"
            + info_rows +
            f"\n## Portas Abertas\n\n{ports_md}"
            f"\n## Riscos\n\n{risks_md}"
            + cves_section
        )

        if history_block:
            content += f"\n{history_block}\n- `{today} {now}` — {len(ports)} porta(s)\n"
        else:
            content += f"\n## Histórico\n\n- `{today} {now}` — {len(ports)} porta(s)\n"

        note.write_text(content, encoding="utf-8")

    # ── Eventos ───────────────────────────────────────────────────────────────

    def log_event(self, event_type: str, detail: str):
        if not self._ready:
            return
        try:
            today = datetime.date.today().isoformat()
            now   = datetime.datetime.now().strftime("%H:%M:%S")
            note  = EVENTS_DIR / f"{today}.md"
            header = f"# 📋 Eventos — {today}\n\n" if not note.exists() else ""
            icon   = {"NOVO": "🟢", "SAIU": "🔴", "SUSPEITO": "🟠", "RISCO": "⚠️"}.get(event_type, "•")
            with open(note, "a", encoding="utf-8") as f:
                f.write(f"{header}- `{now}` {icon} **{event_type}** — {detail}\n")
        except Exception as e:
            logger.error(f"Obsidian log_event: {e}")

    # ── Chat ──────────────────────────────────────────────────────────────────

    def log_chat(self, user_msg: str, ai_reply: str):
        if not self._ready:
            return
        try:
            today = datetime.date.today().isoformat()
            now   = datetime.datetime.now().strftime("%H:%M:%S")
            note  = JARVIS_DIR / f"Chat-{today}.md"
            header = (
                f"---\ndata: {today}\ntipo: chat\ntags: chat JARVIS\n---\n\n"
                f"# 💬 Chat — {today}\n\n"
            ) if not note.exists() else ""
            clean = re.sub(r"\[CMD:[^\]]+\]", "", ai_reply).strip()
            with open(note, "a", encoding="utf-8") as f:
                f.write(
                    f"{header}"
                    f"---\n**`{now}` Você:** {user_msg}\n\n"
                    f"**JARVIS:** {clean}\n\n"
                )
        except Exception as e:
            logger.error(f"Obsidian log_chat: {e}")

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _has_risk(host) -> bool:
        return bool(host.risks and any(
            r for r in host.risks if "Nenhum" not in r and "Sem porta" not in r
        ))

    @staticmethod
    def _modified_today(path: Path) -> bool:
        try:
            mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime)
            return mtime.date() == datetime.date.today()
        except Exception:
            return False
