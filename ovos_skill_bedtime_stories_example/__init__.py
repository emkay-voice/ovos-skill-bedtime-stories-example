# Bedtime stories – made with Emkay Blocks (https://blocks.emkay.ai).
# The blocks are in blocks.json in the repository; open it in Emkay Blocks to change them.
from difflib import SequenceMatcher
from ovos_bus_client.message import Message
from pathlib import Path
import random
from ovos_workshop.skills import OVOSSkill


def _alike(a, b):
    """How alike two sentences are, 0..1."""
    words = lambda s: " ".join("".join(c if c.isalnum() else " " for c in (s or "").lower()).split())
    return SequenceMatcher(None, words(a), words(b)).ratio()


#: what there is to read: (its names, the kind of text, the words for that kind,
#: the texts) – the files are in locale/<language>/, a text is its title on the
#: first line and then a paragraph a line
READING = [
    ("collection_1", "story", "content_type_1", ["read_1_1.txt", "read_1_2.txt"]),
]


class BedtimeStoriesSkill(OVOSSkill):
    def initialize(self):
        # something to read: the reading pipeline (ovos-common-reading-pipeline-plugin) asks us
        self.add_event("ovos.common_reading.search", self._read_search)
        self.add_event(f"ovos.common_reading.fetch_content.{self.skill_id}", self._read_fetch)
        self.add_event("ovos.common_reading.ping", self._read_ping)
        self.add_event("ovos.common_reading.vocabulary.get", self._read_vocabulary)
        self._read_vocabulary()

    def _lines(self, name, lang):
        """The lines of one of our files in a language, or [] when there is none in it."""
        lang = (lang or self.lang).lower().replace("_", "-")
        folders = sorted((Path(__file__).parent / "locale").iterdir(), key=lambda f: f.name.lower() != lang)
        for folder in folders:   # the language itself first, then another of its kind (pt-BR, pt-PT)
            path = folder / name
            if folder.name.split("-")[0].lower() == lang.split("-")[0] and path.exists():
                return [line.strip() for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
        return []

    def _readings(self, lang):
        """What we have to read in a language: [(names, kind, words, [(file, title, paragraphs)])]."""
        out = []
        for names, kind, words, files in READING:
            texts = [(f, lines[0], lines[1:]) for f in files for lines in [self._lines(f, lang)] if len(lines) > 1]
            if texts:
                out.append((self._lines(f"{names}.voc", lang), kind, self._lines(f"{words}.voc", lang), texts))
        return out

    def _read_search(self, message):
        """Someone wants something read: our best text, if we have one in their language."""
        lang = message.data.get("lang") or self.lang
        hint, kind = message.data.get("collection_hint"), message.data.get("content_type")
        phrase = (message.data.get("phrase") or "").strip()
        found = []
        for names, our_kind, _, texts in self._readings(lang):
            if kind and kind != our_kind:
                continue
            if hint and max([_alike(hint, n) for n in names] or [0]) < 0.85:
                continue
            for file, title, _ in texts:
                # a title asked for: how alike; none ("tell me a story"): any of ours
                sure = _alike(phrase, title) if phrase else (1.0 if hint else 0.9)
                if sure >= 0.6:
                    found.append((sure, file, title, names[0] if names else ""))
        if found:
            top = max(f[0] for f in found)
            sure, file, title, collection = random.choice([f for f in found if f[0] == top])
            self.bus.emit(message.reply("ovos.common_reading.search.response", {
                "skill_id": self.skill_id, "content_id": file, "title": title,
                "collection": collection, "confidence": round(sure, 2)}))

    def _read_fetch(self, message):
        """The text that was picked, a paragraph at a time."""
        lines = self._lines(message.data.get("content_id", ""), message.data.get("lang"))
        self.bus.emit(message.reply("ovos.common_reading.fetch_content.response", {"paragraphs": lines[1:]}))

    def _read_ping(self, message):
        """Is anyone there to read? Yes, in the languages we have texts in."""
        readings = self._readings(message.data.get("lang") or self.lang)
        if readings:
            self.bus.emit(message.reply("ovos.common_reading.pong", {
                "skill_id": self.skill_id, "collection": (readings[0][0] or [""])[0]}))

    def _read_vocabulary(self, message=None):
        """Tell the reading pipeline the words for what we have, in each language we have it in."""
        asked = {str(l).lower().split("-")[0] for l in ((message.data.get("langs") if message else None) or [])}
        for folder in sorted((Path(__file__).parent / "locale").iterdir()):
            lang = folder.name.split("-")[0].lower()
            readings = self._readings(folder.name)
            if not readings or (asked and lang not in asked):
                continue
            data = {"skill_id": self.skill_id, "lang": lang,
                    "content_types": {kind: words for _, kind, words, _ in readings},
                    "collections": [n for names, *_ in readings for n in names],
                    "titles": [title for *_, texts in readings for _, title, _ in texts]}
            self.bus.emit(message.reply("ovos.common_reading.vocabulary", data) if message
                          else Message("ovos.common_reading.vocabulary", data))

    def shutdown(self):
        """The reading pipeline stops asking us."""
        self.bus.emit(Message("ovos.common_reading.vocabulary", {"skill_id": self.skill_id, "remove": True}))
        super().shutdown()
