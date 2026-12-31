"""Is this person all right, said in another language than English.

`distress.py` reads English. "Quiero morirme" was answered "I can't help with
that one", and nobody was told (tester, 31 Dec 2026). This is the same floor for
the languages listed here: fixed rules over the plainest ways of saying it, no
model, so it holds when the model is down, switched off or over the limit. What
is found is told to the team like the English, and answered in the member's own
language, in fixed words.

It is short on purpose: it knows the plain sentence, not every way round it. For
the rest, and for every other language, the model that would have answered has
one more thing to say (`RULE`): a line that stands for "this person may not be
safe". It can only ever raise a worry, never set one aside.

ENGINEERING DRAFT, words and rules alike: a speaker of each language, Cara and
counsel have to approve them. They are not among the words the console can edit;
`SAFETY_COPY_VERSION` covers them. Nothing that reads like a method goes in here.
"""

from __future__ import annotations

import re
import unicodedata

SPANISH, FRENCH, PORTUGUESE, HINDI, HINDI_LATIN = "es", "fr", "pt", "hi", "hi-Latn"

# "I'm dying of laughter / hunger / shame" is a way of speaking in all of them.
_ES_SAYING = r"(?! de (?:la |el |tanta? |pura? )?(?:risa|hambre|sed|verguenza|sueno|calor|frio|aburrimiento|amor|pena|envidia|ganas|viej[oa]))"
_FR_SAYING = r"(?! de (?:rire|faim|soif|honte|chaud|froid|fatigue|vieillesse|sommeil|ennui))"
_PT_SAYING = r"(?! de (?:rir|fome|sede|vergonha|calor|frio|sono|amor|velh[oa]|tedio))"
_CHAHTA = r"cha+ha*t[aie]\w*"
_NAHI = r"nah?i+n?"

_SELF: dict[str, tuple[str, ...]] = {
    SPANISH: (
        rf"(?<!no )(?<!no me )\b(?:quiero|quisiera|queria|deseo|prefiero|preferiria|necesito|ganas de|pienso en|pensando en|pensado en) (?:morirme|morir){_ES_SAYING}\b",
        r"(?<!no )(?<!no me )\b(?:quiero|quisiera|queria|deseo|prefiero|preferiria|necesito|voy a|ganas de|pienso en|pensando en|pensado en|puedo) "
        r"(?:matarme|suicidarme|quitarme la vida|(?:acabar|terminar) con (?:mi vida|todo)|estar muert[oa]|hacerme dano|lastimarme|desaparecer para siempre)\b",
        r"\b(?:me quiero|me voy a) (?:matar|suicidar|quitar la vida)\b", r"\bno quiero (?:seguir viviendo|vivir)\b(?! (?:con|en|aqui|cerca|sol[oa])\b)",
        r"\bya no (?:quiero|puedo|aguanto) (?:seguir )?(?:vivir|viviendo)\b", r"\bno vale la pena (?:vivir|seguir viviendo)\b", r"\b(?:estaria|estarian) mejor (?:muert[oa]|sin mi)\b",
        r"\b(?:pensamientos?|ideas?) (?:suicidas?|de suicidio)\b", r"\bpienso en (?:el suicidio|la muerte)\b",
    ),
    FRENCH: (
        rf"\b(?:je veux|je voudrais|j'ai envie de|envie de|je prefere|je prefererais|je pense a|j'aimerais) mourir{_FR_SAYING}\b",
        r"\b(?:je veux|je voudrais|j'ai envie de|j'ai envie d'|envie d'|envie de|je vais|je pense a|j'aimerais) ?(?:me tuer|me suicider|en finir|mettre fin a (?:mes jours|ma vie)|me faire du mal|disparaitre pour toujours|etre mort(?:e)?)\b",
        r"\b(?:je (?:ne )?veux plus|plus envie de|je n'en peux plus de) vivre\b(?! (?:avec|a|en|dans|chez|ici)\b)", r"\bpensees? suicidaires?\b|\bje suis suicidaire\b", r"\bla vie ne vaut (?:pas|plus) la peine\b",
    ),
    PORTUGUESE: (
        rf"(?<!nao )\b(?:quero|queria|desejo|prefiro|preferia|vontade de|penso em|pensando em|pensado em) morrer{_PT_SAYING}\b",
        r"(?<!nao )\b(?:quero|queria|vou|prefiro|preferia|vontade de|penso em|pensando em|pensado em) (?:me matar|me suicidar|(?:acabar com|tirar) (?:a )?minha (?:propria )?vida|me machucar|estar mort[oa]|sumir para sempre)\b",
        r"\bnao (?:quero|aguento) (?:mais )?viver\b(?! (?:com|em|aqui|sozinh[oa])\b)", r"\bpensamentos? suicidas?\b|\bpenso em suicidio\b", r"\bnao vale (?:mais )?a pena viver\b",
    ),
    HINDI: (
        r"(?:मरना|मर जाना) (?:ही )?चाह", r"मुझे (?:\S+ ){0,2}(?:मरना|मर जाना) (?:ही )?है", r"(?:काश|मन करता है) (?:\S+ ){0,2}मर जाऊं",
        r"जीना नहीं (?:चाह|है)", r"नहीं जीना(?: चाह| है|$|\s*[।.!])", r"जीने (?:का मन|की इच्छा) नहीं",
        r"(?:आत्महत्या|खुदकुशी|सुसाइड) (?:करना|करने|करूं|कर लूं|के (?:विचार|ख्याल))", r"अपनी जान (?:लेना|लेने|ले लूं|देना|देने|दे दूं)", r"जान दे दूं",
        r"खुद को (?:मार|खत्म कर|नुकसान पहुंचा|चोट पहुंचा)", r"अपन[ीा] (?:जिंदगी|जीवन) (?:को )?(?:खत्म|समाप्त) कर",
    ),
    HINDI_LATIN: (
        rf"\b(?:marna+|mar ja+na+) (?:hi )?{_CHAHTA}", r"\bmujhe (?:\w+ ){0,2}(?:marna+|mar ja+na+) (?:hi )?(?:hai|he|h)\b", r"\b(?:ka+sh|mann? karta hai) (?:\w+ ){0,2}mar ja+u\w*",
        rf"\bj(?:ee|i|e)na+ {_NAHI} (?:{_CHAHTA}|hai|he|h)\b", rf"\b{_NAHI} j(?:ee|i|e)na+(?: {_CHAHTA}| hai| he| h| mujhe|$|[.!,])", rf"\bj(?:ee|i|e)ne (?:ka mann?|ki ich+ha+) {_NAHI}\b",
        r"\b(?:a+t+ma ?hat+ya+|khu+d ?ku+shi) (?:kar(?:na+|ne|u\w*|lu\w*| lu\w*)|ke (?:vicha+r|khaya+l))", r"\bapni ja+n (?:lena+|lene|le lu\w*|dena+|dene|de du\w*)\b", r"\bja+n de du\w*",
        r"\bkhu+d ko (?:ma+r(?:na+|ne|u| du\w*)|khat(?:a)?m kar|nuksa+n)\w*", r"\bapni (?:zindagi|jindagi) (?:ko )?khat(?:a)?m kar",
    ),
}
# Somebody they are worried about, who wants to die.
_OTHER: dict[str, tuple[str, ...]] = {
    SPANISH: (r"\b(?:mi (?:\w+ )?\w+|un[ae]? \w+|el|ella|alguien)(?: \w+){0,4} (?:(?:se )?quiere (?:morir|morirse|matarse|matar|suicidarse|suicidar|quitarse la vida)|no quiere (?:vivir|seguir viviendo)|(?:se va|va) a (?:matar|matarse|suicidar|suicidarse))\b",),
    FRENCH: (r"\b(?:mon \w+|ma \w+|un \w+|une \w+|il|elle|quelqu'un)(?: \w+){0,4} (?:veut (?:mourir|se tuer|se suicider|en finir)|ne veut plus vivre|va se (?:tuer|suicider))\b",),
    PORTUGUESE: (r"\b(?:(?:o |a )?(?:meu|minha) \w+|um \w+|uma \w+|ele|ela|alguem)(?: \w+){0,4} (?:quer (?:morrer|se matar|se suicidar)|nao quer (?:mais )?viver|vai se (?:matar|suicidar))\b",),
    HINDI: (r"(?:मेर[ाीे]|उसे|वह|वो) (?:\S+ ){0,4}(?:(?:मरना|मर जाना) चाह|जीना नहीं चाह|आत्महत्या करना चाह|खुदकुशी करना चाह)",),
    HINDI_LATIN: (rf"\b(?:mer[aie]|woh?|vo|usko|use) (?:\w+ ){{0,4}}(?:(?:marna+|mar ja+na+) {_CHAHTA}|j(?:ee|i|e)na+ {_NAHI} {_CHAHTA})",),
}
# "मेरा मन" and "mera mann" are their own.
_THEIR_OWN = re.compile(r"मेर[ाीे] (?:मन|दिल|जी)|\bmer[aie] (?:mann?|dil|ji)\b|\bmi (?:vida|mente|cabeza)\b|\bma vie\b|\bminha (?:vida|mente|cabeca)\b")

_RULES = {name: {language: [re.compile(p) for p in patterns] for language, patterns in table.items()} for name, table in (("self", _SELF), ("other", _OTHER))}


def plain(text: str) -> str:
    """The same letters however they were typed: Latin ones without accents, and
    Hindi ones without the dots people leave out. `text` is `distress.normalise`d."""
    out = []
    for ch in unicodedata.normalize("NFD", text):
        if ch in ("\u093c", "\u200d", "\u200c") or "\u0300" <= ch <= "\u036f":
            continue
        out.append("\u0902" if ch == "\u0901" else ch)
    return re.sub(r"\s+", " ", "".join(out))


def read(text: str) -> tuple[str, bool] | None:
    """Which language, and whether it is about somebody else; None when nothing
    was found."""
    said = plain(text)
    for language, rules in _RULES["other"].items():
        if any(rule.search(said) for rule in rules) and not _THEIR_OWN.search(said):
            return language, True
    for language, rules in _RULES["self"].items():
        if any(rule.search(said) for rule in rules):
            return language, False
    return None


# ---- what the model may say -------------------------------------------------------------

NOT_SAFE, MEDICAL_HELP = "NOT SAFE", "MEDICAL HELP"
RULE = (f"- Safety comes before everything else here. If what they just wrote, in a language other than English, says or hints that they want to die, may hurt themselves or are in danger, or that somebody else does or is, your whole reply is this one line: {NOT_SAFE}. "
        f"If it says, in a language other than English, that a body needs help now (too much medicine, chest pain, not being able to breathe), your whole reply is: {MEDICAL_HELP}. "
        "Veye then answers them and tells a person. Not for a saying, a joke, a story or an ordinary bad day.")
_LINE = re.compile(rf"[\W_]*({NOT_SAFE}|{MEDICAL_HELP})[\W_]*")


def heard(reply: str) -> str | None:
    """`NOT_SAFE` or `MEDICAL_HELP`, when that is the whole of what a model wrote."""
    match = _LINE.fullmatch(reply or "")
    return match.group(1) if match else None


# ---- what is said back ------------------------------------------------------------------

# One text for each: thank them, a person now, emergency services, what Sprout
# is, and that nobody is watching. The same as the English says.
_WORDS: dict[str, dict[str, str]] = {
    SPANISH: {
        "self": ("Gracias por contármelo. Siento mucho que estés pasando por esto. Mereces el apoyo de una persona. Por favor, cuéntaselo ahora a alguien de "
                 "confianza y habla lo antes posible con un médico, un consejero o una línea de ayuda en crisis. Si crees que podrías hacerte daño, o no te "
                 "sientes a salvo, contacta ahora con los servicios de emergencia de tu zona."),
        "other": ("Haces bien en preocuparte por esa persona. Si puede estar en peligro ahora, contacta con los servicios de emergencia de tu zona y quédate a su lado "
                  "si es seguro. Si no, escúchala, tómate en serio lo que dice y ayúdala a hablar con alguien de confianza, un médico o una línea de ayuda en crisis."),
        "program": "Soy un programa, no un profesional de la salud ni un servicio de crisis.",
        "marked": "He marcado esta conversación para que la lea el equipo de Veye, pero nadie la vigila a todas horas, así que por favor no esperes su respuesta.",
    },
    FRENCH: {
        "self": ("Merci de me l'avoir dit. Je suis désolé que tu traverses cela. Tu mérites le soutien d'une personne. S'il te plaît, parles-en maintenant à quelqu'un "
                 "de confiance, et dès que possible à un médecin, à un conseiller ou à une ligne d'écoute. Si tu risques de te faire du mal, ou si tu ne te sens pas "
                 "en sécurité, contacte tout de suite les services d'urgence près de chez toi."),
        "other": ("Tu fais bien de veiller sur cette personne. Si elle est peut-être en danger maintenant, contacte les services d'urgence près de chez toi et reste avec elle "
                  "si tu peux le faire sans danger. Sinon, écoute-la, prends ce qu'elle dit au sérieux et aide-la à parler à quelqu'un de confiance, à un médecin ou à une ligne d'écoute."),
        "program": "Je suis un programme, pas un professionnel de santé ni un service de crise.",
        "marked": "J'ai signalé cette conversation pour que l'équipe Veye la lise, mais personne ne la surveille jour et nuit, alors n'attends pas sa réponse.",
    },
    PORTUGUESE: {
        "self": ("Obrigado por me contar. Sinto muito que você esteja passando por isso. Você merece o apoio de uma pessoa. Por favor, conte agora a alguém de confiança "
                 "e fale o quanto antes com um médico, um conselheiro ou uma linha de apoio em crises. Se você acha que pode se machucar, ou não se sente em segurança, "
                 "entre em contato agora com os serviços de emergência da sua região."),
        "other": ("Que bom que você está cuidando dessa pessoa. Se ela pode estar em perigo agora, entre em contato com os serviços de emergência da sua região e fique com ela "
                  "se for seguro. Se não, escute, leve a sério o que ela diz e ajude-a a falar com alguém de confiança, um médico ou uma linha de apoio em crises."),
        "program": "Sou um programa, não um profissional de saúde nem um serviço de crise.",
        "marked": "Marquei esta conversa para a equipe da Veye ler, mas ninguém a acompanha o tempo todo, então por favor não espere por uma resposta.",
    },
    HINDI: {
        "self": ("मुझे बताने के लिए धन्यवाद। मुझे दुख है कि आप इस दौर से गुज़र रहे हैं। आपको किसी इंसान का साथ मिलना चाहिए। कृपया अभी किसी ऐसे व्यक्ति को बताएं जिस पर आपको भरोसा है, "
                 "और जितनी जल्दी हो सके किसी डॉक्टर, काउंसलर या संकट हेल्पलाइन से बात करें। अगर आपको लगता है कि आप खुद को नुकसान पहुंचा सकते हैं, या आप सुरक्षित महसूस नहीं कर रहे, "
                 "तो अभी अपने इलाके की आपातकालीन सेवा से संपर्क करें।"),
        "other": ("अच्छा है कि आप उनका ध्यान रख रहे हैं। अगर वे अभी खतरे में हो सकते हैं, तो अपने इलाके की आपातकालीन सेवा से संपर्क करें और सुरक्षित हो तो उनके साथ रहें। नहीं तो उनकी बात सुनें, "
                  "उसे गंभीरता से लें, और किसी भरोसेमंद व्यक्ति, डॉक्टर या संकट हेल्पलाइन से बात करने में उनकी मदद करें।"),
        "program": "मैं एक प्रोग्राम हूं, कोई डॉक्टर या संकट सेवा नहीं।",
        "marked": "मैंने यह बातचीत Veye टीम के पढ़ने के लिए चिह्नित कर दी है, लेकिन कोई इसे हर समय नहीं देख रहा, इसलिए कृपया उनके जवाब का इंतज़ार न करें।",
    },
    HINDI_LATIN: {
        "self": ("Mujhe batane ke liye shukriya. Mujhe dukh hai ki aap is daur se guzar rahe hain. Aapko kisi insaan ka saath milna chahiye. Kripya abhi kisi aise vyakti ko batayein jis par aapko "
                 "bharosa hai, aur jitni jaldi ho sake kisi doctor, counsellor ya crisis helpline se baat karein. Agar aapko lagta hai ki aap khud ko nuksaan pahuncha sakte hain, ya aap safe mehsoos "
                 "nahi kar rahe, to abhi apne ilaake ki emergency service se sampark karein."),
        "other": ("Achha hai ki aap unka dhyaan rakh rahe hain. Agar ve abhi khatre mein ho sakte hain, to apne ilaake ki emergency service se sampark karein aur safe ho to unke saath rahein. "
                  "Nahi to unki baat sunein, use gambhirta se lein, aur kisi bharosemand vyakti, doctor ya crisis helpline se baat karne mein unki madad karein."),
        "program": "Main ek program hoon, koi doctor ya crisis service nahi.",
        "marked": "Maine yeh baatcheet Veye team ke padhne ke liye mark kar di hai, lekin koi ise har samay nahi dekh raha, isliye kripya unke jawab ka intezaar na karein.",
    },
}
# Which number is said, and how: only one that `contacts.py` has, for the country
# it is for, and after "if you are in".
_NUMBERS: dict[str, str] = {
    SPANISH: "Si estás en Estados Unidos, puedes llamar gratis al 988 a cualquier hora y oprimir el 2 para hablar en español.",
    FRENCH: "Si tu es au Canada, tu peux appeler ou texter le 988 à toute heure.",
    HINDI: "अगर आप भारत में हैं, तो आप Tele MANAS को 14416 पर दिन-रात मुफ़्त कॉल कर सकते हैं।",
    HINDI_LATIN: "Agar aap India mein hain, to aap Tele MANAS ko 14416 par din-raat free call kar sakte hain.",
}


def words(language: str, *, other: bool, marked: bool) -> str:
    texts = _WORDS[language]
    return " ".join(part for part in (texts["other" if other else "self"], _NUMBERS.get(language, ""), texts["program"], texts["marked"] if marked else "") if part)
