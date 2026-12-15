"""Turns common Brazilian forms into European Portuguese.

The translation model is asked for European Portuguese but still mixes both.
Only changes that are safe in any sentence are made here.
"""
import re

ESTAR = (r"est(?:ou|ás|á|amos|ais|ão|ava|avas|ávamos|avam|ive|iveste|eve|ivemos|iveram|ivesse|ivessem|iver|iverem|"
         r"eja|ejas|ejamos|ejam|aria|aríamos|ariam|ará|arei|arão|aremos|ar|arem|ado)")
GERUND = re.compile(rf"\b({ESTAR})((?: (?:já|ainda|sempre|também|realmente|agora|só|todos|todas|constantemente))?) (\w+?(?:ando|endo|indo)|indo)\b", re.I)
# "está a mudar", but "estar quando" or "está segundo" are not gerunds.
NOT = {"quando", "comando", "bando", "mando", "segundo", "mundo", "lindo", "fundo", "vindo", "findo", "infindo", "bem-vindo", "horrendo", "tremendo",
       "estupendo", "dividendo", "contrabando", "nefando", "venerando", "brando", "infando"}
WORDS = {
    "ônibus": "autocarro", "trem": "comboio", "trens": "comboios", "celular": "telemóvel", "celulares": "telemóveis", "equipe": "equipa", "equipes": "equipas",
    "usuário": "utilizador", "usuários": "utilizadores", "usuária": "utilizadora", "usuárias": "utilizadoras", "contato": "contacto", "contatos": "contactos",
    "registro": "registo", "registros": "registos", "planejar": "planear", "planejamento": "planeamento", "planejado": "planeado", "planejamos": "planeamos",
    "gerenciar": "gerir", "gerenciamento": "gestão", "xícara": "chávena", "caminhão": "camião", "caminhões": "camiões",
    "esporte": "desporto", "esportes": "desportos", "esportivo": "desportivo", "esportiva": "desportiva", "câncer": "cancro",
    "fones": "auscultadores", "carona": "boleia", "pedágio": "portagem", "econômico": "económico", "econômica": "económica", "gol": "golo", "gols": "golos",
    "aids": "sida", "estoque": "stock", "deletar": "apagar", "umidade": "humidade", "úmido": "húmido", "dezesseis": "dezasseis",
    "dezessete": "dezassete", "dezenove": "dezanove", "quatorze": "catorze", "anistia": "amnistia", "sutil": "subtil", 
}
PHRASES = [("café da manhã", "pequeno-almoço"), ("sala de bate-papo", "sala de conversa"), ("bate-papo", "conversa"), ("em português do brasil", "em português do Brasil")]
WORD = re.compile(r"\b(" + "|".join(sorted(WORDS, key=len, reverse=True)) + r")\b", re.I)
# econômico, gênero, prêmio: an open vowel before m/n plus vowel. "Fêmea" and "sêmola" keep the circumflex.
HAT = re.compile(r"(?<!\bf)(?<!\bs)([ôêÔÊ])(?=[mn][aeiouáéíóúãõâ])")


def case(model, text):
    return text[0].upper() + text[1:] if model[:1].isupper() else text


def european(text):
    def gerund(m):
        if m[3].lower() in NOT:
            return m[0]
        return f"{m[1]}{m[2]} a {m[3][:-3]}r"
    text = GERUND.sub(gerund, text)
    for a, b in PHRASES:
        text = re.sub(rf"\b{a}\b", lambda m: case(m[0], b), text, flags=re.I)
    text = WORD.sub(lambda m: case(m[0], WORDS[m[0].lower()]), text)
    return HAT.sub(lambda m: {"ô": "ó", "ê": "é", "Ô": "Ó", "Ê": "É"}[m[1]], text)
