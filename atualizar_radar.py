#!/usr/bin/env python3
"""
Motor de Coleta, Filtragem e Análise Tributária com IA — Radar Fiscal Cerbras
Executa via GitHub Actions ou localmente (importado pelo app_radar.py).
Usa apenas biblioteca padrão do Python (sem dependências externas).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

BRT = timezone(timedelta(hours=-3))
DIR = Path(__file__).resolve().parent
DEFAULT_JSON = DIR / "atualizacoes.json"
USER_AGENT = "Mozilla/5.0 (compatible; RadarFiscalCerbras/2.0; +interno-cerbras)"

# Modelos em ordem de preferência (fallback automático)
GEMINI_MODELS = [
    "gemini-2.5-flash",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
]

BRIEFING_PADRAO = {
    "titulo": "Briefing do dia — Foco em Risco e Ação",
    "bullets": [
        "Risco Operacional: Ano-teste em curso exige destaque de CBS (0,9%) e IBS (0,1%) nos documentos fiscais para garantir dispensa do recolhimento.",
        "Ação Prioritária: Validar regras de CST e cClassTrib (v1.71) no ERP para evitar rejeição de NF-e/CT-e e perda futura de créditos financeiros.",
        "Prazo Estratégico: Acompanhar deliberação do Senado sobre a alíquota de referência da CBS (proposta TCU de 11,3%) até 15/12/2026.",
    ],
    "acao_prioritaria": "Auditar a parametrização de CST e cClassTrib nas emissões de NF-e e CT-e da Cerbras.",
}

ALERTAS_PADRAO = [
    {
        "tipo": "critico",
        "titulo": "Campos obrigatórios nas notas (Ano-Teste)",
        "texto": "NF-e, NFC-e e CT-e exigem destaque de CBS/IBS. O descumprimento das obrigações acessórias afasta a dispensa de recolhimento.",
        "prazo": "Já em vigor — validar no ERP",
    },
    {
        "tipo": "atencao",
        "titulo": "Alíquota de Referência CBS — Senado",
        "texto": "Cálculo técnico do TCU apontou 11,3468%. Senado tem até 15/12 para fixar a alíquota de 2027, impactando precificação e margem.",
        "prazo": "Até 15/12/2026",
    },
]

PRAZOS_PADRAO = [
    {
        "quando": "Contínuo",
        "urgencia": "urgente",
        "titulo": "Validação diária de NF-e / NFC-e / CT-e",
        "detalhe": "Conferir CST, cClassTrib e destaque de CBS/IBS nas operações de saída e entrada.",
    },
    {
        "quando": "15/12/2026",
        "urgencia": "atencao",
        "titulo": "Senado — Fixação da alíquota CBS 2027",
        "detalhe": "Revisar formação de preços e projeção de fluxo de caixa conforme alíquota aprovada.",
    },
    {
        "quando": "31/12/2026",
        "urgencia": "normal",
        "titulo": "Fechamento de Estoque e Créditos",
        "detalhe": "Levantamento de inventário para transição PIS/Cofins -> CBS em 01/01/2027.",
    },
]

NTS_CRITICAS = [
    "NT 2025.002 (v1.53) — Adequações NF-e/NFC-e (CST, cClassTrib e grupos CBS/IBS)",
    "NT 2026.008 (v1.01) — Valor líquido do produto e regras de cálculo por fora",
    "Tabela cClassTrib + Informe Técnico 2025.002 v1.71",
    "Orientação Técnica CFC nº 01/2026 — Evidenciação contábil no ano-teste",
]

FONTES_FIXAS_BASELINE = [
    {
        "data": "04/11/2026",
        "titulo": "Governo publica Medida Provisória regulamentando o Imposto Seletivo e regras de transição do IPI",
        "fonte": "Ministério da Fazenda / DOU",
        "url": "https://www.in.gov.br/consulta/-/buscar/dou?q=medida+provisoria+imposto+seletivo",
        "resumo": "Regulamentação do Imposto Seletivo e transição do IPI com impacto direto na indústria.",
    },
    {
        "data": "02/11/2026",
        "titulo": "CBS de 11,3% surpreende empresas e pressiona preços, dizem especialistas",
        "fonte": "Portal da Reforma Tributária",
        "url": "https://www.reformatributaria.com/iva/aliquota-de-113-da-cbs-surpreende-empresas-e-pressiona-precos-dizem-especialistas/",
        "resumo": "Nota técnica do TCU estima alíquota de referência da CBS em 11,3468% para 2027.",
    },
]

RSS_FEEDS = [
    {
        "id": "portal_rt",
        "url": "https://www.reformatributaria.com/feed/",
        "fonte": "Portal da Reforma Tributária",
    },
    {
        "id": "rfb",
        "url": "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/reforma-tributaria-do-consumo/ultimas-noticias/noticias/RSS",
        "fonte": "Receita Federal",
    },
    {
        "id": "cfc",
        "url": "https://cfc.org.br/feed/",
        "fonte": "CFC",
    },
    {
        "id": "fenacon",
        "url": "https://fenacon.org.br/feed/",
        "fonte": "FENACON",
    },
    {
        "id": "contabeis",
        "url": "https://www.contabeis.com.br/rss/noticias/",
        "fonte": "Portal Contábeis",
    },
]

# Termos relevantes para Lucro Real, Indústria, DF-e e Reforma Tributária
RSS_PALAVRAS_CHAVE = [
    "cbs",
    "ibs",
    "iva",
    "reforma tributária",
    "reforma tributaria",
    "nota técnica",
    "nota tecnica",
    "nt 202",
    "nf-e",
    "nfe",
    "ct-e",
    "cte",
    "nfs-e",
    "cclasstrib",
    "split payment",
    "lucro real",
    "imposto seletivo",
    "ato conjunto",
    "comitê gestor",
    "comite gestor",
    "cgibs",
    "apuracao assistida",
    "apuração assistida",
    "crédito financeiro",
    "credito financeiro",
    "alíquota de referência",
    "aliquota de referencia",
    "lc 214",
    "lei complementar 214",
    "dere",
    "ipi",
    "pis/cofins",
    "sped",
    "efd",
]

# Termos de ruído para descartar matérias irrelevantes
PALAVRAS_IGNORAR = [
    "prêmio olívio",
    "premio olivio",
    "mesa-redonda",
    "contabilidade imobiliária",
    "eleições crc",
    "eleicoes crc",
    "horóscopo",
    "concurso público",
    "vaga de emprego",
    "simples nacional",
    "mei ",
]

MAX_NOTICIAS = 25

URLS_MONITORADAS = [
    {"id": "portal_rt", "url": "https://www.reformatributaria.com/", "label": "Portal da Reforma Tributária"},
    {"id": "rfb", "url": "https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/reforma-tributaria-do-consumo", "label": "Receita Federal — RTC"},
    {"id": "nfe", "url": "https://www.nfe.fazenda.gov.br", "label": "Portal Nacional NF-e"},
    {"id": "cfc", "url": "https://cfc.org.br", "label": "Conselho Federal de Contabilidade"},
]


def agora_brt() -> datetime:
    return datetime.now(BRT)


def revisao_label(dt: datetime | None = None) -> str:
    meses = {
        1: "jan", 2: "fev", 3: "mar", 4: "abr", 5: "mai", 6: "jun",
        7: "jul", 8: "ago", 9: "set", 10: "out", 11: "nov", 12: "dez",
    }
    d = dt or agora_brt()
    return f"{d.day:02d} {meses[d.month]}/{d.year}"


def limpar_html(texto: str) -> str:
    if not texto:
        return ""
    sem_tags = re.sub(r"<[^>]+>", " ", texto)
    decodificado = html.unescape(sem_tags)
    return re.sub(r"\s+", " ", decodificado).strip()


def fetch_text(url: str, timeout: int = 20) -> tuple[bool, str, str]:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            charset = resp.headers.get_content_charset() or "utf-8"
            page_html = raw.decode(charset, errors="replace")
        m = re.search(r"<title[^>]*>(.*?)</title>", page_html, re.I | re.S)
        title = limpar_html(m.group(1))[:120] if m else "(sem título)"
        return True, title, page_html[:4000]
    except Exception as exc:  # noqa: BLE001
        return False, str(exc)[:120], ""


def checar_fontes() -> list[dict]:
    resultados = []
    for item in URLS_MONITORADAS:
        ok, info, _ = fetch_text(item["url"])
        resultados.append({
            "id": item["id"],
            "label": item["label"],
            "url": item["url"],
            "ok": ok,
            "titulo_pagina": info if ok else None,
            "erro": None if ok else info,
            "verificado_em": agora_brt().isoformat(timespec="seconds"),
        })
    return resultados


def _item_relevante(titulo: str, resumo: str = "") -> bool:
    texto = f"{titulo} {resumo}".lower()
    if any(bad in texto for bad in PALAVRAS_IGNORAR):
        return False
    return any(kw in texto for kw in RSS_PALAVRAS_CHAVE)


def _data_br(pub: str) -> str:
    if not pub:
        return agora_brt().strftime("%d/%m/%Y")
    try:
        return parsedate_to_datetime(pub).astimezone(BRT).strftime("%d/%m/%Y")
    except Exception:  # noqa: BLE001
        return agora_brt().strftime("%d/%m/%Y")


def buscar_rss() -> list[dict]:
    coletadas, vistos = [], set()
    for feed in RSS_FEEDS:
        try:
            req = urllib.request.Request(feed["url"], headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=18) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)

            # Suporta RSS 2.0 (<item>) e Atom (<entry>)
            items = root.findall(".//item")
            if not items:
                items = root.findall(".//{http://www.w3.org/2005/Atom}entry")

            for it in items:
                title = limpar_html(
                    it.findtext("title")
                    or it.findtext("{http://www.w3.org/2005/Atom}title")
                    or ""
                )
                link = (
                    it.findtext("link")
                    or ""
                ).strip()
                if not link:
                    atom_link = it.find("{http://www.w3.org/2005/Atom}link")
                    if atom_link is not None:
                        link = (atom_link.attrib.get("href") or "").strip()

                pub = (
                    it.findtext("pubDate")
                    or it.findtext("{http://www.w3.org/2005/Atom}updated")
                    or it.findtext("{http://www.w3.org/2005/Atom}published")
                    or ""
                ).strip()

                desc_raw = (
                    it.findtext("description")
                    or it.findtext("{http://www.w3.org/2005/Atom}summary")
                    or it.findtext("{http://www.w3.org/2005/Atom}content")
                    or ""
                )
                resumo = limpar_html(desc_raw)[:380]

                if title and link and link not in vistos and _item_relevante(title, resumo):
                    vistos.add(link)
                    coletadas.append({
                        "data": _data_br(pub),
                        "titulo": title,
                        "fonte": feed["fonte"],
                        "url": link,
                        "resumo": resumo,
                    })
        except Exception as exc:  # noqa: BLE001
            print(f"[aviso] Falha no feed {feed['id']}: {exc}")
            continue
    return coletadas


def ordenar_noticias(noticias: list[dict]) -> list[dict]:
    def parse_data(n: dict) -> datetime:
        try:
            return datetime.strptime(n.get("data", ""), "%d/%m/%Y")
        except Exception:  # noqa: BLE001
            return datetime.min

    return sorted(noticias, key=parse_data, reverse=True)


def mesclar_noticias(rss_itens: list[dict], json_path: Path = DEFAULT_JSON) -> list[dict]:
    """
    Preserva o histórico recente de notícias válidas do JSON anterior,
    adiciona novas do RSS marcando 'novo': True apenas para as inéditas,
    e mantém até MAX_NOTICIAS ordenadas por data.
    """
    antigas_map: dict[str, dict] = {}
    if json_path.exists():
        try:
            dados_antigos = json.loads(json_path.read_text(encoding="utf-8"))
            for n in dados_antigos.get("noticias", []):
                u = (n.get("url") or "").strip()
                if u:
                    item_copia = dict(n)
                    # Remove selo 'novo' de itens já conhecidos em execuções anteriores
                    item_copia.pop("novo", None)
                    antigas_map[u] = item_copia
        except Exception:  # noqa: BLE001
            pass

    combinadas: dict[str, dict] = {}

    # 1. Novas coletadas agora
    for n in rss_itens:
        u = (n.get("url") or "").strip()
        if not u:
            continue
        item = dict(n)
        if u not in antigas_map:
            item["novo"] = True
        else:
            # Preserva eventual edição manual se houver
            item.setdefault("resumo", antigas_map[u].get("resumo", ""))
        combinadas[u] = item

    # 2. Histórico anterior (para não perder matérias se um RSS oscilar)
    for u, item_antigo in antigas_map.items():
        if u not in combinadas and _item_relevante(item_antigo.get("titulo", ""), item_antigo.get("resumo", "")):
            combinadas[u] = item_antigo

    # 3. Baseline mínimo caso seja a primeira execução sem internet
    if not combinadas:
        for base in FONTES_FIXAS_BASELINE:
            combinadas[base["url"]] = dict(base)

    return ordenar_noticias(list(combinadas.values()))[:MAX_NOTICIAS]


def _chamar_gemini(prompt: str, api_key: str) -> dict | None:
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.2,
        },
    }
    body = json.dumps(payload).encode("utf-8")

    for model in GEMINI_MODELS:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
        req = urllib.request.Request(
            url,
            data=body,
            headers={"Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                resp_data = json.loads(resp.read().decode("utf-8"))
            texto_ia = (
                resp_data["candidates"][0]["content"]["parts"][0]["text"]
                .replace("```json", "")
                .replace("```", "")
                .strip()
            )
            parsed = json.loads(texto_ia)
            print(f"[ia] Briefing gerado com sucesso via {model}")
            return parsed
        except Exception as exc:  # noqa: BLE001
            print(f"[ia] Falha no modelo {model}: {exc}")
            continue
    return None


def gerar_briefing_com_ia(noticias: list[dict]) -> tuple[dict, str]:
    api_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    fallback = {
        "briefing": BRIEFING_PADRAO,
        "alertas": ALERTAS_PADRAO,
        "prazos": PRAZOS_PADRAO,
        "novas_normas": [],
    }
    if not api_key:
        print("[ia] GEMINI_API_KEY não configurada. Usando fallback.")
        return fallback, "fallback_sem_chave"

    noticias_info = "\n".join(
        [
            f"- DATA: {n.get('data', '')} | FONTE: {n.get('fonte', '')} | TÍTULO: {n.get('titulo', '')} | RESUMO: {n.get('resumo', 'N/D')} | LINK: {n.get('url', '')}"
            for n in noticias[:18]
        ]
    )

    hoje_str = agora_brt().strftime("%d/%m/%Y")
    prompt = f"""
Você é um Consultor Tributário Sênior especialista em Lucro Real (indústria cerâmica/manufatura) e na Reforma Tributária Brasileira (EC 132/2023, LC 214/2025, CBS, IBS, Imposto Seletivo, NF-e/CT-e).
Data de referência hoje: {hoje_str}.

Analise as notícias e resumos coletados abaixo:
{noticias_info}

Retorne APENAS um objeto JSON válido com a seguinte estrutura exata:
{{
  "briefing": {{
    "titulo": "Briefing do dia — Foco em Risco e Ação",
    "bullets": [
      "Risco Fiscal: Resumo objetivo focado em exposição a multa, glosa de crédito ou impacto no fluxo de caixa.",
      "Ação Operacional: O que o time contábil/fiscal e TI devem validar hoje no ERP ou nos documentos fiscais.",
      "Radar Regulatório: Principal movimentação legislativa, técnica (NT/Ato Conjunto) ou prazo em destaque."
    ],
    "acao_prioritaria": "Uma frase direta e acionável com a prioridade máxima do departamento fiscal hoje."
  }},
  "alertas": [
    {{
      "tipo": "critico",
      "titulo": "Título curto do alerta",
      "texto": "Explicação técnica do risco de multa, perda de crédito de IBS/CBS ou impacto no caixa da empresa.",
      "prazo": "Data limite ou 'Já em vigor'"
    }}
  ],
  "prazos": [
    {{
      "quando": "DD/MM/AAAA ou Contínuo",
      "urgencia": "urgente",
      "titulo": "Nome do prazo ou obrigação",
      "detalhe": "Ação prática exigida do time fiscal/contábil."
    }}
  ],
  "novas_normas": [
    {{
      "tipo": "NT",
      "titulo": "Identificação oficial da norma (ex: NT 2026.008, MP xxx, Ato Conjunto xx)",
      "descricao": "Resumo prático do que muda para empresas do Lucro Real.",
      "link": "URL oficial ou da notícia",
      "instituicao": "RFB, CGIBS, Senado, TCU ou CFC"
    }}
  ]
}}

REGRAS OBRIGATÓRIAS:
1. Em 'alertas', gere entre 2 e 4 cards usando apenas os tipos: "critico", "atencao" ou "info".
2. Em 'prazos', gere entre 3 e 5 itens usando apenas urgencia: "urgente", "atencao" ou "normal".
3. Em 'novas_normas', extraia apenas atos normativos reais citados nas notícias (tipo deve ser: "MP", "Lei", "Decreto", "NT", "IN" ou "Ato"). Se nenhum ato novo foi publicado nas notícias acima, retorne lista vazia [].
4. Seja técnico, direto e evite generalidades. Foque em Lucro Real, aproveitamento de créditos, leiautes de DF-e (CST, cClassTrib) e alíquotas de transição.
"""

    dados = _chamar_gemini(prompt, api_key)
    if not dados or not isinstance(dados, dict):
        return fallback, "fallback_erro_api"

    return {
        "briefing": dados.get("briefing") or BRIEFING_PADRAO,
        "alertas": dados.get("alertas") or ALERTAS_PADRAO,
        "prazos": dados.get("prazos") or PRAZOS_PADRAO,
        "novas_normas": dados.get("novas_normas") if isinstance(dados.get("novas_normas"), list) else [],
    }, "ia_ok"


def montar_payload(monitoramento: list[dict], noticias: list[dict], origem: str = "github_actions") -> dict:
    hoje = agora_brt()
    dados_ia, status_ia = gerar_briefing_com_ia(noticias)
    return {
        "gerado_em": hoje.isoformat(timespec="seconds"),
        "versao": "2.0",
        "revisao_radar": revisao_label(hoje),
        "automacao": {
            "origem": origem,
            "status_ia": status_ia,
            "fontes_ok": sum(1 for m in monitoramento if m["ok"]),
            "fontes_total": len(monitoramento),
            "monitoramento": monitoramento,
        },
        "briefing": dados_ia["briefing"],
        "alertas": dados_ia["alertas"],
        "prazos": dados_ia["prazos"],
        "novas_normas": dados_ia["novas_normas"],
        "noticias": noticias,
        "nts_criticas_lucro_real": NTS_CRITICAS,
    }


def executar_atualizacao(json_path: Path = DEFAULT_JSON, usar_rss: bool = True, origem: str = "github_actions") -> dict:
    monitoramento = checar_fontes()
    rss_itens = buscar_rss() if usar_rss else []
    noticias = mesclar_noticias(rss_itens, json_path=json_path)
    payload = montar_payload(monitoramento, noticias, origem=origem)
    json_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return payload


def main() -> None:
    parser = argparse.ArgumentParser(description="Atualizador do Radar Fiscal Cerbras")
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON, help="Caminho do arquivo JSON de saída")
    parser.add_argument("--rss", action="store_true", help="Coleta feeds RSS oficiais e portais tributários")
    args = parser.parse_args()

    payload = executar_atualizacao(json_path=args.json, usar_rss=args.rss, origem="github_actions")
    print(f"Gravado com sucesso em {args.json} | IA: {payload['automacao']['status_ia']} | Notícias: {len(payload['noticias'])}")


if __name__ == "__main__":
    main()
