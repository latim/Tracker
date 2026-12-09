import base64
import ctypes
import json
import os
import sys
import threading
import time
import tkinter as tk
from concurrent.futures import ThreadPoolExecutor

if sys.stdout is None:
    sys.stdout = open(os.devnull, "w")
if sys.stderr is None:
    sys.stderr = open(os.devnull, "w")

import requests
import urllib3
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

try:
    from PIL import Image, ImageDraw, ImageTk
except ImportError:
    print("Falta instalar o Pillow. Roda: pip install pillow")
    raise SystemExit(1)

urllib3.disable_warnings()

REGIAO = "br"
SHARD = "na"
POS_X, POS_Y = 10, 10
TECLA_MOSTRAR = 0x09
INTERVALO = 2
AVISO_SEGUNDOS = 5
ALPHA = 0.92
MOSTRAR_INIMIGOS = True
RESPEITAR_NOMES_OCULTOS = True

ESCALA = 1.35


def E(v):
    return int(round(v * ESCALA))


ICONE = E(22)
ALTURA_LINHA = E(28)
ALTURA_HEADER = E(24)
ESPACO_TIMES = E(6)
LARGURA = E(290)
LARGURA_TEXTO = E(330)
X_AGENTE, X_NICK, X_RANK, X_PICO = E(12), E(42), E(198), E(244)
BARRA = E(3)

FUNDO = "#0f1923"
FUNDO_ALT = "#132130"
FUNDO_INI = "#1a1419"
FUNDO_INI_ALT = "#201519"
FUNDO_HEADER = "#0a1219"
BORDA = "#243445"
COR_TEXTO = "#ECE8E1"
COR_PICO = "#8A97A6"
COR_ALIADO = "#3DDC97"
COR_INIMIGO = "#FF5A5F"
COR_EU = "#FFD166"

GLZ = f"https://glz-{REGIAO}-1.{SHARD}.a.pvp.net"
PD = f"https://pd.{SHARD}.a.pvp.net"
PASTA_APP = os.path.join(os.environ.get("LOCALAPPDATA") or os.path.dirname(os.path.abspath(__file__)),
                         "ValorantOverlay")
ICON_DIR = os.path.join(PASTA_APP, "icones")
DADOS_CACHE = os.path.join(ICON_DIR, "dados.json")
LANCZOS = getattr(Image, "Resampling", Image).LANCZOS

SESSAO = requests.Session()
SESSAO.mount("https://", HTTPAdapter(
    pool_maxsize=16,
    max_retries=Retry(total=2, backoff_factor=0.2, status_forcelist=(502, 503, 504)),
))


def ler_lockfile():
    caminho = os.path.join(os.environ["LOCALAPPDATA"], "Riot Games", "Riot Client", "Config", "lockfile")
    with open(caminho) as f:
        _, _, porta, senha, _ = f.read().split(":")
    return porta, senha


def montar_headers():
    porta, senha = ler_lockfile()
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_token = ex.submit(lambda: requests.get(
            f"https://127.0.0.1:{porta}/entitlements/v1/token",
            auth=("riot", senha), verify=False, timeout=5).json())
        f_versao = ex.submit(lambda: SESSAO.get(
            "https://valorant-api.com/v1/version", timeout=10).json()["data"]["riotClientVersion"])
        r = f_token.result()
        versao = f_versao.result()
    if "accessToken" not in r:
        raise RuntimeError(f"client da Riot nao liberou o token (Valorant aberto e logado?). Resposta: {r}")
    plataforma = base64.b64encode(json.dumps({
        "platformType": "PC", "platformOS": "Windows",
        "platformOSVersion": "10.0.19042.1.256.64bit", "platformChipset": "Unknown",
    }).encode()).decode()
    headers = {
        "Authorization": f"Bearer {r['accessToken']}",
        "X-Riot-Entitlements-JWT": r["token"],
        "X-Riot-ClientPlatform": plataforma,
        "X-Riot-ClientVersion": versao,
    }
    return headers, r["subject"]


def carregar_ranks():
    tiers = SESSAO.get("https://valorant-api.com/v1/competitivetiers", timeout=10).json()["data"][-1]["tiers"]
    nomes = {t["tier"]: t["tierName"].title() for t in tiers}
    urls = {t["tier"]: t.get("smallIcon") for t in tiers if t.get("smallIcon")}
    return nomes, urls


def carregar_agentes():
    dados = SESSAO.get("https://valorant-api.com/v1/agents?isPlayableCharacter=true", timeout=10).json()["data"]
    nomes = {a["uuid"].lower(): a["displayName"] for a in dados}
    urls = {a["uuid"].lower(): a.get("displayIconSmall") or a.get("displayIcon") for a in dados}
    return nomes, urls


def carregar_dados_estaticos():
    try:
        with open(DADOS_CACHE, encoding="utf-8") as f:
            d = json.load(f)
        if time.time() - d["ts"] < 7 * 86400:
            return ({int(k): v for k, v in d["rank_nomes"].items()},
                    {int(k): v for k, v in d["rank_urls"].items()},
                    d["ag_nomes"], d["ag_urls"])
    except Exception:
        pass
    with ThreadPoolExecutor(max_workers=2) as ex:
        f_ranks = ex.submit(carregar_ranks)
        f_agentes = ex.submit(carregar_agentes)
        rank_nomes, rank_urls = f_ranks.result()
        ag_nomes, ag_urls = f_agentes.result()
    try:
        os.makedirs(ICON_DIR, exist_ok=True)
        with open(DADOS_CACHE, "w", encoding="utf-8") as f:
            json.dump({"ts": time.time(), "rank_nomes": rank_nomes, "rank_urls": rank_urls,
                       "ag_nomes": ag_nomes, "ag_urls": ag_urls}, f)
    except Exception:
        pass
    return rank_nomes, rank_urls, ag_nomes, ag_urls


def baixar_um(nome, url):
    caminho = os.path.join(ICON_DIR, nome)
    if not url or os.path.exists(caminho):
        return
    try:
        r = SESSAO.get(url, timeout=10)
        if r.ok:
            with open(caminho + ".tmp", "wb") as f:
                f.write(r.content)
            os.replace(caminho + ".tmp", caminho)
    except Exception:
        pass


def preparar_estaticos(estado):
    try:
        os.makedirs(ICON_DIR, exist_ok=True)
        rank_nomes, rank_urls, ag_nomes, ag_urls = carregar_dados_estaticos()
        estado["rank_nomes"] = rank_nomes
        estado["ag_nomes"] = ag_nomes
        itens = [(f"rank_{t}.png", u) for t, u in rank_urls.items()]
        itens += [(f"agente_{a}.png", u) for a, u in ag_urls.items()]
        with ThreadPoolExecutor(max_workers=10) as ex:
            list(ex.map(lambda i: baixar_um(*i), itens))
    except Exception as e:
        print(f"aviso: nao consegui baixar os icones ({type(e).__name__}); uso texto no lugar", flush=True)
    estado["icones_prontos"] = True


def achar_partida(headers, puuid):
    for base in ("pregame", "core-game"):
        r = SESSAO.get(f"{GLZ}/{base}/v1/players/{puuid}", headers=headers, timeout=5)
        if r.status_code != 200:
            continue
        mid = r.json()["MatchID"]
        m = SESSAO.get(f"{GLZ}/{base}/v1/matches/{mid}", headers=headers, timeout=5)
        if m.status_code == 200:
            dados = m.json()
            return dados.get("Players") or (dados.get("AllyTeam") or {}).get("Players", [])
    return []


def pegar_nomes(headers, puuids):
    r = SESSAO.put(f"{PD}/name-service/v2/players", headers=headers, json=puuids, timeout=5)
    if not r.ok:
        return {}
    nomes = {}
    for p in r.json():
        nomes[p["Subject"]] = f"{p['GameName']}#{p['TagLine']}" if p.get("GameName") else "Oculto"
    return nomes


def pegar_ranks(headers, puuid):
    try:
        r = SESSAO.get(f"{PD}/mmr/v1/players/{puuid}", headers=headers, timeout=5)
    except requests.exceptions.RequestException:
        return None
    if r.status_code == 404:
        return 0, 0
    if not r.ok:
        return None
    d = r.json()
    ult = d.get("LatestCompetitiveUpdate") or {}
    atual = ult.get("TierAfterUpdate", 0) or 0
    pico = atual
    comp = (d.get("QueueSkills") or {}).get("competitive") or {}
    for temporada in (comp.get("SeasonalInfoBySeasonID") or {}).values():
        temporada = temporada or {}
        pico = max(pico, int(temporada.get("Rank") or 0), int(temporada.get("CompetitiveTier") or 0))
        for tier in (temporada.get("WinsByTier") or {}):
            pico = max(pico, int(tier))
    return atual, pico


def curto(tier, nomes):
    if tier < 3:
        return "Unr"
    partes = nomes.get(tier, "?").split()
    return f"{partes[0][:3]} {partes[1]}" if len(partes) > 1 else partes[0][:3]


def registrar(estado, msg):
    if estado.get("status") != msg:
        estado["status"] = msg
        print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def worker(estado):
    headers = puuid = None
    t_login = 0
    t_cache = time.time()
    conectado = False
    cache_nomes, cache_rank = {}, {}
    while True:
        try:
            if headers is None or time.time() - t_login > 1200:
                headers, puuid = montar_headers()
                t_login = time.time()
                if not conectado:
                    conectado = True
                    estado["aviso_ate"] = time.time() + AVISO_SEGUNDOS
                    registrar(estado, "conectado ao Valorant")
            if time.time() - t_cache > 900:
                cache_nomes.clear()
                cache_rank.clear()
                t_cache = time.time()

            jogadores = achar_partida(headers, puuid)
            linhas = []
            if jogadores:
                meu_time = next((p.get("TeamID") for p in jogadores if p["Subject"] == puuid), None)
                alvo = [p for p in jogadores if p.get("TeamID") == meu_time or MOSTRAR_INIMIGOS]
                faltam_nomes = [p["Subject"] for p in alvo if p["Subject"] not in cache_nomes]
                pendentes = [p["Subject"] for p in alvo if p["Subject"] not in cache_rank]

                if faltam_nomes or pendentes:
                    with ThreadPoolExecutor(max_workers=6) as ex:
                        f_nomes = ex.submit(pegar_nomes, headers, faltam_nomes) if faltam_nomes else None
                        resultados = list(ex.map(lambda sub: pegar_ranks(headers, sub), pendentes))
                        if f_nomes:
                            cache_nomes.update(f_nomes.result())
                    for sub, res in zip(pendentes, resultados):
                        if res is not None:
                            cache_rank[sub] = res

                nomes_rank = estado.get("rank_nomes", {})
                nomes_agentes = estado.get("ag_nomes", {})
                for p in alvo:
                    s = p["Subject"]
                    dados = cache_rank.get(s)
                    oculto = bool((p.get("PlayerIdentity") or {}).get("Incognito"))
                    nick = "Oculto" if (oculto and RESPEITAR_NOMES_OCULTOS) else cache_nomes.get(s, "?")
                    agente_id = (p.get("CharacterID") or "").lower()
                    linha = {
                        "aliado": p.get("TeamID") == meu_time,
                        "eu": s == puuid,
                        "nick": nick[:15],
                        "agente_id": agente_id,
                        "agente": nomes_agentes.get(agente_id, "-"),
                        "tier_atual": None, "tier_pico": None,
                        "atual_txt": "...", "pico_txt": "...",
                    }
                    if dados is not None:
                        atual, pico = dados
                        linha.update({
                            "tier_atual": atual if atual >= 3 else 0,
                            "tier_pico": pico if pico >= 3 else 0,
                            "atual_txt": curto(atual, nomes_rank),
                            "pico_txt": curto(pico, nomes_rank),
                        })
                    linhas.append(linha)
                linhas.sort(key=lambda l: not l["aliado"])
            estado["linhas"] = linhas
            registrar(estado, f"{len(linhas)} jogadores na partida" if linhas else "sem partida (entra no agent select)")
        except requests.exceptions.RequestException as e:
            registrar(estado, f"rede instavel ({type(e).__name__}), tentando de novo")
            time.sleep(1)
            continue
        except Exception as e:
            headers = None
            conectado = False
            estado["linhas"] = []
            registrar(estado, f"erro: {type(e).__name__}: {e}")
        time.sleep(INTERVALO)


def criar_icone(tam=64):
    pasta = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    foto = os.path.join(pasta, "icone_app.png")
    if os.path.exists(foto):
        try:
            return Image.open(foto).convert("RGBA").resize((tam, tam), LANCZOS)
        except Exception:
            pass
    im = Image.new("RGBA", (tam, tam), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, tam - 1, tam - 1], radius=tam // 5, fill=(15, 25, 35, 255))
    pts = [(0.20, 0.25), (0.38, 0.25), (0.50, 0.62), (0.62, 0.25), (0.80, 0.25), (0.56, 0.80), (0.44, 0.80)]
    d.polygon([(x * tam, y * tam) for x, y in pts], fill=(255, 70, 85, 255))
    return im


CHAVE_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
NOME_RUN = "ValorantOverlay"


def comando_autostart():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{pyw if os.path.exists(pyw) else sys.executable}" "{os.path.abspath(__file__)}"'


def autostart_ativo():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN) as k:
            winreg.QueryValueEx(k, NOME_RUN)
        return True
    except Exception:
        return False


def definir_autostart(ligar):
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, CHAVE_RUN, 0, winreg.KEY_SET_VALUE) as k:
            if ligar:
                winreg.SetValueEx(k, NOME_RUN, 0, winreg.REG_SZ, comando_autostart())
            else:
                winreg.DeleteValue(k, NOME_RUN)
    except Exception as e:
        print(f"aviso: nao consegui mexer no autostart ({e})", flush=True)


def iniciar_bandeja(estado):
    try:
        import pystray
    except ImportError:
        print("aviso: sem pystray, rodando sem icone na bandeja (pip install pystray)", flush=True)
        return None

    def sair(icon, item):
        estado["sair"] = True
        icon.stop()

    def alternar_autostart(icon, item):
        definir_autostart(not autostart_ativo())

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: f"Status: {(estado.get('status') or 'iniciando...')[:45]}",
                         None, enabled=False),
        pystray.MenuItem("Iniciar com o Windows", alternar_autostart, checked=lambda item: autostart_ativo()),
        pystray.MenuItem("Sair", sair),
    )
    icon = pystray.Icon("ValorantOverlay", criar_icone(64), "Valorant Overlay  |  segure TAB na partida", menu)
    icon.run_detached()
    return icon


def ja_esta_rodando():
    try:
        ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\ValorantOverlayTAB")
        return ctypes.windll.kernel32.GetLastError() == 183
    except Exception:
        return False


def tornar_click_through(root):
    root.update_idletasks()
    user32 = ctypes.windll.user32
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    estilo = user32.GetWindowLongW(hwnd, -20)
    user32.SetWindowLongW(hwnd, -20, estilo | 0x80000 | 0x20 | 0x80)


def montar_itens(linhas):
    if not linhas or "texto" in linhas[0]:
        return linhas
    itens = []
    for aliado in (True, False):
        grupo = [l for l in linhas if l["aliado"] == aliado]
        if not grupo:
            continue
        if itens:
            itens.append({"tipo": "espaco"})
        itens.append({"tipo": "header", "aliado": aliado, "n": len(grupo)})
        itens += [dict(l, tipo="jogador", idx=i) for i, l in enumerate(grupo)]
    return itens


def altura_item(it):
    if it.get("tipo") == "header":
        return ALTURA_HEADER
    if it.get("tipo") == "espaco":
        return ESPACO_TIMES
    return ALTURA_LINHA


def main():
    if ja_esta_rodando():
        return
    estado = {"linhas": [], "status": None, "icones_prontos": False, "aviso_ate": 0, "sair": False}
    print("Overlay rodando. Segura TAB pra ver (sem partida, mostra uma linha de status).", flush=True)
    threading.Thread(target=preparar_estaticos, args=(estado,), daemon=True).start()
    threading.Thread(target=worker, args=(estado,), daemon=True).start()
    bandeja = iniciar_bandeja(estado)

    root = tk.Tk()
    root.overrideredirect(True)
    root.attributes("-topmost", True)
    root.attributes("-alpha", 0.0)
    root.configure(bg=FUNDO)
    canvas = tk.Canvas(root, bg=FUNDO, highlightthickness=0, width=LARGURA, height=1)
    canvas.pack()
    root.geometry(f"{LARGURA}x1+{POS_X}+{POS_Y}")
    tornar_click_through(root)

    ui = {"desenhado": None}
    imagens = {}
    fonte = ("Segoe UI Semibold", E(10))
    fonte_header = ("Segoe UI", E(8), "bold")
    fonte_pequena = ("Segoe UI", E(8), "bold")
    fonte_label = ("Segoe UI", E(7), "bold")

    def icone(tipo, chave):
        k = (tipo, chave)
        if k in imagens:
            return imagens[k]
        caminho = os.path.join(ICON_DIR, f"{tipo}_{chave}.png")
        if not os.path.exists(caminho):
            return None
        try:
            im = Image.open(caminho).convert("RGBA").resize((ICONE, ICONE), LANCZOS)
            imagens[k] = ImageTk.PhotoImage(im)
        except Exception:
            return None
        return imagens[k]

    def desenhar_header(y0, it, largura):
        cor = COR_ALIADO if it["aliado"] else COR_INIMIGO
        canvas.create_rectangle(0, y0, largura, y0 + ALTURA_HEADER, fill=FUNDO_HEADER, outline="")
        canvas.create_line(0, y0 + ALTURA_HEADER - 1, largura, y0 + ALTURA_HEADER - 1, fill=cor)
        meio = y0 + ALTURA_HEADER // 2
        canvas.create_oval(X_AGENTE, meio - E(3), X_AGENTE + E(6), meio + E(3), fill=cor, outline="")
        titulo = "SEU TIME" if it["aliado"] else "INIMIGOS"
        canvas.create_text(X_AGENTE + E(14), meio, text=titulo, anchor="w", font=fonte_header, fill=cor)
        canvas.create_text(X_RANK + ICONE // 2, meio, text="ATUAL", font=fonte_label, fill=COR_PICO)
        canvas.create_text(X_PICO + ICONE // 2, meio, text="PICO", font=fonte_label, fill=COR_PICO)

    def desenhar_jogador(y0, l, largura):
        meio = y0 + ALTURA_LINHA // 2
        listra = l["idx"] % 2 == 1
        if l["aliado"]:
            bg = FUNDO_ALT if listra else FUNDO
        else:
            bg = FUNDO_INI_ALT if listra else FUNDO_INI
        cor = COR_ALIADO if l["aliado"] else COR_INIMIGO
        canvas.create_rectangle(0, y0, largura, y0 + ALTURA_LINHA, fill=bg, outline="")
        canvas.create_rectangle(0, y0, BARRA, y0 + ALTURA_LINHA, fill=cor, outline="")

        faltou = False
        if l["agente_id"]:
            im = icone("agente", l["agente_id"])
            if im:
                canvas.create_image(X_AGENTE, meio, image=im, anchor="w")
            else:
                faltou = True
                canvas.create_text(X_AGENTE, meio, text=l["agente"][:2], anchor="w", font=fonte_pequena, fill=COR_TEXTO)

        cor_nick = COR_EU if l.get("eu") else COR_TEXTO
        canvas.create_text(X_NICK, meio, text=l["nick"], anchor="w", font=fonte, fill=cor_nick)

        im = icone("rank", l["tier_atual"]) if l["tier_atual"] is not None else None
        if im:
            canvas.create_image(X_RANK, meio, image=im, anchor="w")
        else:
            faltou = faltou or l["tier_atual"] is not None
            canvas.create_text(X_RANK, meio, text=l["atual_txt"], anchor="w", font=fonte_pequena, fill=COR_TEXTO)

        im = icone("rank", l["tier_pico"]) if l["tier_pico"] is not None else None
        if im:
            canvas.create_image(X_PICO, meio, image=im, anchor="w")
        else:
            faltou = faltou or l["tier_pico"] is not None
            canvas.create_text(X_PICO, meio, text=l["pico_txt"], anchor="w", font=fonte_pequena, fill=COR_PICO)
        return faltou

    def desenhar(itens, largura):
        y = 0
        faltou = False
        for it in itens:
            tipo = it.get("tipo")
            if "texto" in it:
                cor = COR_ALIADO if it.get("aviso") else COR_PICO
                canvas.create_rectangle(0, y, largura, y + ALTURA_LINHA, fill=FUNDO, outline="")
                canvas.create_rectangle(0, y, BARRA, y + ALTURA_LINHA, fill=cor, outline="")
                canvas.create_text(X_AGENTE, y + ALTURA_LINHA // 2, text=it["texto"][:60], anchor="w",
                                   font=fonte, fill=COR_TEXTO)
            elif tipo == "header":
                desenhar_header(y, it, largura)
            elif tipo == "jogador":
                faltou |= desenhar_jogador(y, it, largura)
            y += altura_item(it)
        canvas.create_rectangle(0, 0, largura - 1, max(1, y) - 1, outline=BORDA)
        return y, faltou

    def atualizar():
        if estado["sair"]:
            root.destroy()
            return
        segurando = bool(ctypes.windll.user32.GetAsyncKeyState(TECLA_MOSTRAR) & 0x8000)
        if segurando:
            linhas = estado["linhas"] or [{"texto": f"[overlay ok] {estado.get('status') or 'iniciando...'}"}]
        elif time.time() < estado["aviso_ate"]:
            linhas = [{"texto": "Tracker ativo  |  segure TAB na partida", "aviso": True}]
        else:
            linhas = []
        itens = montar_itens(linhas)
        largura = LARGURA_TEXTO if (itens and "texto" in itens[0]) else LARGURA

        if itens != ui["desenhado"]:
            canvas.delete("all")
            altura, faltou = desenhar(itens, largura)
            altura = max(1, altura)
            canvas.config(width=largura, height=altura)
            root.geometry(f"{largura}x{altura}+{POS_X}+{POS_Y}")
            root.attributes("-alpha", ALPHA if itens else 0.0)
            root.attributes("-topmost", True)
            ui["desenhado"] = None if (faltou and not estado["icones_prontos"]) else [dict(i) for i in itens]
        root.after(50, atualizar)

    atualizar()
    root.mainloop()
    if bandeja:
        bandeja.stop()


if __name__ == "__main__":
    main()
