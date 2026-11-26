"""Accès Linear en lecture seule : une API GraphQL, une clé personnelle, aucune mutation."""

from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from .config import CONFIG_PATH, Config
from .models import (
    CLOSED_STATES,
    Comment,
    InboxView,
    Issue,
    Note,
    OPEN_STATES,
    Paper,
    Person,
    Pull,
    Relation,
    Tag,
    Work,
    initials_face,
    parse_day,
    parse_ts,
)
from .queries import (
    DONE_QUERY,
    INBOX_FALLBACK,
    INBOX_QUERY,
    ORDER_QUERY,
    PEOPLE_QUERY,
    PROBE_FALLBACK,
    PROBE_QUERY,
    WHO,
    WORK_QUERY,
)

API = "https://api.linear.app/graphql"
STATUS_PAGE = "https://linearstatus.com"
KEY_FILE = CONFIG_PATH.parent / "token"
KEYCHAIN_SERVICE = "lineartodo"
# Une clé personnelle Linear commence par ce préfixe et s'envoie telle quelle ; un jeton
# OAuth, lui, se présente en porteur.
KEY_PREFIX = "lin_api_"
EPOCH = datetime.fromtimestamp(0, tz=timezone.utc)
# Linear plafonne à 5 000 requêtes et 3 000 000 points de complexité par heure et par clé.
MAX_PEOPLE = 250


class LinearError(Exception):
    """Échec d'un appel Linear, avec de quoi le qualifier : 5xx, refus, réseau, quota.

    Le code et le document servent à dire *quoi* est dégradé, pas seulement que ça a échoué.
    """

    def __init__(self, message: str, status: int | None = None, path: str = "") -> None:
        super().__init__(message)
        self.status = status
        self.path = path

    @property
    def kind(self) -> str:
        """Nature de l'échec, parce que le remède n'est pas le même.

        Le quota se règle en attendant le réarmement horaire, un refus en changeant la clé,
        une panne en attendant Linear. Les confondre enverrait chercher au mauvais endroit, et
        le quota n'est pas une panne de Linear : c'est notre propre consommation.
        """
        text = str(self).lower()
        if self.status == 429 or "rate limit" in text or "ratelimited" in text:
            return "quota"
        if self.status is not None and self.status >= 500:
            return "panne"
        if self.status in (401, 403, 404):
            return "refus"
        if self.status is None:
            return "réseau"
        return "erreur"


def _run(cmd: list[str], feed: str | None = None) -> str | None:
    try:
        out = subprocess.run(cmd, capture_output=True, text=True, timeout=20, input=feed)
    except (OSError, subprocess.SubprocessError):
        return None
    return out.stdout.strip() or None if out.returncode == 0 else None


def store_key(value: str) -> str:
    """Range une clé dans le trousseau, et dit ce qui a cloché le cas échéant.

    La clé passe par l'entrée standard de `security`, pas par ses arguments : dans le second
    cas elle serait lisible dans la liste des processus le temps de l'appel. `security` la
    demande deux fois, d'où les deux lignes.
    """
    value = (value or "").strip()
    if not value:
        return "clé vide"
    done = _run(
        ["/usr/bin/security", "add-generic-password", "-U", "-a", getpass.getuser(), "-s", KEYCHAIN_SERVICE, "-w"],
        feed=f"{value}\n{value}\n",
    )
    if done is None:
        return "le trousseau a refusé l'écriture"
    return ""


def _person(node: dict | None) -> Person | None:
    if not node:
        return None
    return Person(
        id=node.get("id") or "",
        display_name=node.get("displayName") or node.get("name") or "?",
        name=node.get("name") or "",
        email=node.get("email") or "",
        avatar=node.get("avatarUrl") or "",
        initials=node.get("initials") or "",
        colour=node.get("avatarBackgroundColor") or "",
        active=bool(node.get("active", True)),
        is_bot=bool(node.get("app")),
        status=" ".join(part for part in [node.get("statusEmoji") or "", node.get("statusLabel") or ""] if part),
        last_seen=parse_ts(node.get("lastSeen")),
    )


def _face_of(node: dict | None) -> str:
    who = _person(node)
    return who.face if who else ""


def _comment(node: dict | None) -> Comment | None:
    if not node:
        return None
    author = _person(node.get("user"))
    bot = (node.get("botActor") or {}).get("name") or ""
    parent = node.get("parent") or {}
    parent_author = (parent.get("user") or {}).get("displayName") or ""
    return Comment(
        id=node.get("id") or "",
        author=author.display_name if author else (bot or "inconnu"),
        author_face=author.face if author else initials_face((bot or "?")[:2], "#8a8f98"),
        created_at=parse_ts(node.get("createdAt")) or EPOCH,
        url=node.get("url") or "",
        body=(node.get("body") or "").strip(),
        is_bot=bool(bot) or bool((node.get("user") or {}).get("app")),
        is_mine=bool((node.get("user") or {}).get("isMe")),
        resolved=bool(node.get("resolvedAt")),
        parent_id=node.get("parentId") or parent.get("id") or "",
        parent_author=parent_author,
        quoted=node.get("quotedText") or "",
        reactions=tuple(
            ((entry.get("emoji") or ""), ((entry.get("user") or {}).get("displayName") or ""))
            for entry in (node.get("reactions") or [])
        ),
    )


def _relations(node: dict) -> tuple[tuple[Relation, ...], tuple[Relation, ...]]:
    """Ce que ce ticket bloque, et ce qui le bloque.

    Un enregistrement de relation va du ticket source vers le ticket lié : `relations` porte
    ceux que je bloque, `inverseRelations` ceux qui me bloquent. C'est la seule lecture qui
    distingue « j'attends quelqu'un » de « quelqu'un m'attend ».
    """
    mine, against = [], []
    for entry in ((node.get("relations") or {}).get("nodes") or []):
        other = entry.get("relatedIssue") or {}
        mine.append(
            Relation(
                type=entry.get("type") or "",
                other=other.get("identifier") or "",
                title=(other.get("title") or "").strip(),
                state=((other.get("state") or {}).get("type") or ""),
                assignee=((other.get("assignee") or {}).get("displayName") or ""),
            )
        )
    for entry in ((node.get("inverseRelations") or {}).get("nodes") or []):
        other = entry.get("issue") or {}
        if (entry.get("type") or "") != "blocks":
            continue  # « duplicate » ou « related » ne contraignent aucun travail
        against.append(
            Relation(
                type="blocks",
                other=other.get("identifier") or "",
                title=(other.get("title") or "").strip(),
                state=((other.get("state") or {}).get("type") or ""),
                assignee=((other.get("assignee") or {}).get("displayName") or ""),
            )
        )
    return tuple(mine), tuple(against)


def _children(node: dict) -> tuple[Relation, ...]:
    """Sous-tickets, dans la même forme que les autres liens : un enfant est un lien typé."""
    return tuple(
        Relation(
            type="child",
            other=entry.get("identifier") or "",
            title=(entry.get("title") or "").strip(),
            state=((entry.get("state") or {}).get("type") or ""),
            assignee=((entry.get("assignee") or {}).get("displayName") or ""),
        )
        for entry in ((node.get("children") or {}).get("nodes") or [])
    )


def _tags(node: dict) -> tuple[Tag, ...]:
    """Étiquettes du ticket, chacune avec le groupe dont elle relève."""
    return tuple(
        Tag(
            name=(entry.get("name") or "").strip(),
            colour=entry.get("color") or "",
            group=((entry.get("parent") or {}).get("name") or ""),
        )
        for entry in ((node.get("labels") or {}).get("nodes") or [])
        if entry.get("name")
    )


def _pulls(node: dict) -> tuple[Pull, ...]:
    """Pull requests rattachées, tirées des pièces jointes GitHub.

    `metadata` est un objet libre : on n'en garde que ce qui se dessine, et une pièce sans
    numéro n'en est pas une — un lien collé à la main n'a pas à passer pour une PR.
    """
    pulls = []
    for entry in ((node.get("attachments") or {}).get("nodes") or []):
        if (entry.get("sourceType") or "") != "github":
            continue
        data = entry.get("metadata") or {}
        number = data.get("number")
        if not isinstance(number, int):
            continue
        status = str(data.get("status") or ("draft" if data.get("draft") else "open"))
        pulls.append(Pull(number=number, status=status, url=data.get("url") or entry.get("url") or ""))
    return tuple(sorted(pulls, key=lambda pull: pull.number))


def _moved_at(node: dict, started, triaged, created):
    """Date du dernier changement d'état, ou la meilleure approximation qui reste.

    L'historique la donne quand il l'a gardée. Sinon, c'est que le ticket n'a jamais bougé
    depuis un des jalons que Linear date lui-même : le début, le tri, ou la création.
    """
    for entry in ((node.get("history") or {}).get("nodes") or []):
        if entry.get("toState") and entry.get("createdAt"):
            return parse_ts(entry["createdAt"])
    return started or triaged or created


# Un appel au product owner : un verbe de décision, puis « product owner » dans la même phrase.
# Les formulations employées vont de « À ARBITRER PRODUCT OWNER » à « A CONFIRMER PAR PRODUCT
# OWNER » ; exiger le verbe écarte les phrases qui ne font que parler du product owner.
ARBITRATION = re.compile(
    r"\b(?:arbitrer|arbitrage|confirmer|valider|trancher|decider)\b[^.\n]{0,24}\bproduct\s*owner\b"
)


def _arbitrations(text: str) -> int:
    """Combien de fois la description demande une décision au product owner.

    Casse, accents, ponctuation et gras Markdown sont mis à plat avant la recherche : la même
    demande s'écrit de dix façons, et aucune ne doit passer à travers.
    """
    plain = unicodedata.normalize("NFD", text or "").encode("ascii", "ignore").decode()
    return len(ARBITRATION.findall(re.sub(r"[*_`]+", " ", re.sub(r"\s+", " ", plain)).lower()))


def _paper(node: dict | None) -> Paper | None:
    """Un document Linear, réduit à ce qui se dessine et à ce qu'il documente."""
    if not node or not node.get("id"):
        return None
    author = _person(node.get("creator"))
    return Paper(
        id=node["id"],
        title=(node.get("title") or "sans titre").strip(),
        url=node.get("url") or "",
        issue=((node.get("issue") or {}).get("identifier") or ""),
        project_id=((node.get("project") or {}).get("id") or ""),
        author=author.display_name if author else "",
        author_face=author.face if author else "",
        updated_at=parse_ts(node.get("updatedAt")),
    )


def _issue(node: dict | None, source: str = "") -> Issue | None:
    if not node:
        return None
    state = node.get("state") or {}
    team = node.get("team") or {}
    cycle = node.get("cycle") or {}
    project = node.get("project") or {}
    parent = node.get("parent") or {}
    assignee = _person(node.get("assignee"))
    relations, blocked_by = _relations(node)
    comments = tuple(
        found for found in (_comment(entry) for entry in ((node.get("comments") or {}).get("nodes") or [])) if found
    )
    faces = {comment.author: comment.author_face for comment in comments if comment.author_face}
    if assignee:
        faces.setdefault(assignee.display_name, assignee.face)
    # L'historique arrive du plus récent au plus ancien : la première transition vers un état
    # clos est la bonne. Une clôture faite par une automatisation n'a pas d'auteur humain.
    closed_by, closed_face = "", ""
    for entry in ((node.get("history") or {}).get("nodes") or []):
        target = (entry.get("toState") or {}).get("type") or ""
        if target not in CLOSED_STATES:
            continue
        if entry.get("actor"):
            closed_by = (entry["actor"].get("displayName") or "").strip()
            closed_face = _face_of(entry["actor"])
        else:
            closed_by = (entry.get("botActor") or {}).get("name") or "une automatisation"
            closed_face = initials_face(closed_by[:2], "#8a8f98")
        break
    return Issue(
        id=node.get("id") or "",
        identifier=node.get("identifier") or "",
        title=(node.get("title") or "").strip(),
        url=node.get("url") or "",
        team=team.get("key") or "",
        team_name=team.get("name") or "",
        state=state.get("name") or "",
        state_type=state.get("type") or "",
        colour=state.get("color") or "",
        priority=int(node.get("priority") or 0),
        assignee=assignee.display_name if assignee else "",
        assignee_face=assignee.face if assignee else "",
        creator=((node.get("creator") or {}).get("displayName") or ""),
        creator_face=_face_of(node.get("creator")),
        project=(project.get("name") or ""),
        project_id=(project.get("id") or ""),
        project_colour=(project.get("color") or ""),
        milestone=((node.get("projectMilestone") or {}).get("name") or ""),
        cycle=(f"cycle {int(cycle['number'])}" if cycle.get("number") is not None else ""),
        parent=(parent.get("identifier") or ""),
        parent_title=((parent.get("title") or "").strip()),
        parent_state=((parent.get("state") or {}).get("type") or ""),
        parent_url=(parent.get("url") or ""),
        branch=(node.get("branchName") or ""),
        arbitrations=_arbitrations(node.get("description") or ""),
        labels=_tags(node),
        pulls=_pulls(node),
        parent_colour=((parent.get("state") or {}).get("color") or ""),
        children=_children(node),
        estimate=node.get("estimate"),
        due=parse_day(node.get("dueDate")),
        created_at=parse_ts(node.get("createdAt")),
        updated_at=parse_ts(node.get("updatedAt")),
        started_at=parse_ts(node.get("startedAt")),
        moved_at=_moved_at(
            node, parse_ts(node.get("startedAt")), parse_ts(node.get("triagedAt")), parse_ts(node.get("createdAt"))
        ),
        closed_at=parse_ts(node.get("completedAt")) or parse_ts(node.get("canceledAt")),
        snoozed_until=parse_ts(node.get("snoozedUntilAt")),
        sla_at=parse_ts(node.get("slaBreachesAt")),
        completed=bool(node.get("completedAt")),
        canceled=bool(node.get("canceledAt")),
        trashed=bool(node.get("trashed")),
        comments=comments,
        relations=relations,
        blocked_by=blocked_by,
        closed_by=closed_by,
        closed_by_face=closed_face,
        faces=faces,
        sources={source} if source else set(),
    )


def _note(node: dict) -> Note:
    issue = _issue(node.get("issue")) or _issue(node.get("relatedIssue"))
    comment = _comment(node.get("comment"))
    parent = node.get("parentComment") or {}
    entity, entity_key, url = "", "", node.get("url") or ""
    for field, label in (("project", "projet"), ("initiative", "initiative"), ("customer", "client")):
        block = node.get(field) or {}
        if block:
            entity = f"{label} {block.get('name') or ''}".strip()
            entity_key = block.get("id") or ""
            url = url or block.get("url") or ""
    # Linear regroupe les commentaires d'un document par fil, que nomme son premier message.
    entity_key = entity_key or node.get("parentCommentId") or node.get("commentId") or node.get("documentId") or ""
    if not url:
        url = (comment.url if comment else "") or (issue.url if issue else "")
    return Note(
        id=node.get("id") or "",
        type=node.get("type") or "",
        category=node.get("category") or "",
        created_at=parse_ts(node.get("createdAt")) or EPOCH,
        updated_at=parse_ts(node.get("updatedAt")) or parse_ts(node.get("createdAt")) or EPOCH,
        read_at=parse_ts(node.get("readAt")),
        archived_at=parse_ts(node.get("archivedAt")),
        snoozed_until=parse_ts(node.get("snoozedUntilAt")),
        title=(node.get("title") or "").strip(),
        subtitle=(node.get("subtitle") or "").strip(),
        url=url,
        actor=((node.get("actor") or {}).get("displayName") or (node.get("botActor") or {}).get("name") or ""),
        actor_face=(
            _face_of(node.get("actor"))
            or ((node.get("botActor") or {}).get("avatarUrl") or "")
            or initials_face(((node.get("botActor") or {}).get("name") or "?")[:2], "#8a8f98")
        ),
        issue=issue,
        comment=comment,
        parent_comment_mine=bool((parent.get("user") or {}).get("isMe")),
        reaction=node.get("reactionEmoji") or "",
        entity=entity,
        entity_key=entity_key,
        unsnoozed_at=parse_ts(node.get("unsnoozedAt")),
        grouping=node.get("groupingKey") or "",
    )


def _view(data: dict) -> InboxView:
    """Réglages de l'écran Inbox, lus avec la boîte. Sans réglage enregistré, ceux de Linear."""
    prefs = (data.get("userViewPreferences") or {}).get("preferences") or {}
    return InboxView(
        read=bool(prefs.get("showReadItems")),
        snoozed=bool(prefs.get("showSnoozedItems")),
        unread_first=bool(prefs.get("showUnreadItemsFirst")),
        ordering=prefs.get("inboxViewOrdering") or "",
        grouping=prefs.get("inboxViewGrouping") or "",
        priority=bool((data.get("userSettings") or {}).get("priorityInboxEnabled")),
    )


def who_filter(user_id: str | None) -> dict:
    """Filtre d'utilisateur : moi, ou la personne observée.

    Une seule fonction pour les deux, sinon chaque recherche aurait sa variante « en tant que »
    et l'une finirait par oublier la bascule.
    """
    return {"id": {"eq": user_id}} if user_id else {"isMe": {"eq": True}}


def _iso(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=max(1, days))).isoformat()


def _scoped(cfg: Config, base: dict) -> dict:
    keys = cfg.team_keys()
    return {"and": [base, {"team": {"key": {"in": keys}}}]} if keys else base


def work_variables(cfg: Config, user_id: str | None, rows: int = 40) -> dict:
    """La recherche de mes tickets ouverts : assignés à moi, pas encore clos.

    Le backlog est toujours demandé, même quand le menu ne le montre pas : la carte, elle, doit
    tout dessiner — un sous-ticket resté en backlog manquait au plan sans qu'on sache pourquoi.
    C'est le menu qui écarte ensuite ce qu'il ne veut pas voir.
    """
    return {
        "n": max(5, min(rows, 100)),
        "mine": _scoped(cfg, {"assignee": who_filter(user_id), "state": {"type": {"in": list(OPEN_STATES)}}}),
        # Les documents se filtrent sur un ticket imbriqué, et ce filtre-là ne supporte pas la
        # clause d'état : avec elle, Linear ne rend rien. On ne lui demande donc que l'assigné.
        "assigned": _scoped(cfg, {"assignee": who_filter(user_id)}),
    }


def done_variables(cfg: Config, user_id: str | None) -> dict:
    """Les tickets sortis de ma liste : clos, annulés, doublons, ou partis à la corbeille.

    Aucune clause d'état ici : un ticket supprimé garde celui qu'il avait, et `IssueFilter` ne
    sait pas filtrer la corbeille. On demande donc mes tickets récemment bougés, archives
    comprises, et c'est la lecture qui garde ce qui n'est plus ouvert.
    """
    return {
        "n": max(10, min(cfg.closed_rows * 4, 100)),
        "done": _scoped(
            cfg,
            {"assignee": who_filter(user_id), "updatedAt": {"gt": _iso(cfg.closed_days)}},
        ),
    }


class Linear:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self._key: str | None = None
        self.key_origin = ""
        self.requests_left: int | None = None
        self.complexity_left: int | None = None
        # `notificationsUnreadCount` est marqué interne par Linear : au premier refus, on
        # cesse de le demander et la sonde se passe du compte officiel.
        self.counts_unread = True
        # Idem pour les champs de présentation (`title`, `url`, `category`) de la boîte.
        self.rich_inbox = True
        # Sens de pagination des notifications, mesuré une fois : None tant qu'on ne sait pas.
        self.newest_first: bool | None = None

    def key(self, refresh: bool = False) -> str:
        if self._key and not refresh:
            return self._key
        self._key, self.key_origin = None, ""
        if self.cfg.api_key_command:
            self._key = _run(list(self.cfg.api_key_command))
            self.key_origin = "api_key_command (réglage)"
        if not self._key:
            self._key = _run(
                ["/usr/bin/security", "find-generic-password", "-a", getpass.getuser(), "-s", KEYCHAIN_SERVICE, "-w"]
            )
            self.key_origin = f"trousseau macOS (service « {KEYCHAIN_SERVICE} »)"
        if not self._key and KEY_FILE.exists():
            self._key = KEY_FILE.read_text().strip() or None
            self.key_origin = str(KEY_FILE)
        if not self._key:
            self._key = os.environ.get("LINEAR_API_KEY") or os.environ.get("LINEAR_TOKEN")
            self.key_origin = "variable d'environnement LINEAR_API_KEY / LINEAR_TOKEN"
        if not self._key:
            self.key_origin = ""
            raise LinearError(
                "Aucune clé d'API Linear. Crée-la sur linear.app/settings/account/security, puis "
                f"`security add-generic-password -a \"$USER\" -s {KEYCHAIN_SERVICE} -w '<clé>'`, "
                f"ou écris-la dans {KEY_FILE}."
            )
        return self._key

    def _authorization(self) -> str:
        key = self.key()
        return key if key.startswith(KEY_PREFIX) else f"Bearer {key}"

    def _remember_limits(self, headers) -> None:
        for name, attribute in (
            ("X-RateLimit-Requests-Remaining", "requests_left"),
            ("X-RateLimit-Complexity-Remaining", "complexity_left"),
        ):
            raw = headers.get(name)
            if raw is None:
                continue
            try:
                setattr(self, attribute, int(raw))
            except (TypeError, ValueError):
                continue

    def graphql(self, document: str, variables: dict, name: str = "") -> dict:
        body = json.dumps({"query": document, "variables": variables}).encode()
        request = urllib.request.Request(API, data=body, method="POST")
        request.add_header("Authorization", self._authorization())
        request.add_header("Content-Type", "application/json")
        request.add_header("User-Agent", "LinearTodo")
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                self._remember_limits(response.headers)
                payload = json.loads(response.read() or b"null") or {}
        except urllib.error.HTTPError as exc:
            self._remember_limits(exc.headers)
            detail = (exc.read() or b"").decode()[:200]
            if exc.code == 401:
                self.key(refresh=True)
            raise LinearError(f"Linear {exc.code} sur {name or 'graphql'} : {detail}", status=exc.code, path=name) from exc
        except urllib.error.URLError as exc:
            raise LinearError(f"Réseau indisponible ({exc.reason})", path=name) from exc
        except TimeoutError as exc:
            # urllib lève TimeoutError sans l'emballer dans URLError : sans cette branche, une
            # lenteur réseau tuait le cycle au lieu d'être une panne passagère.
            raise LinearError("Délai dépassé côté réseau", path=name) from exc
        except OSError as exc:
            # Connexion coupée en cours de lecture : ni URLError, ni TimeoutError.
            raise LinearError(f"Réseau interrompu ({exc})", path=name) from exc
        except json.JSONDecodeError as exc:
            # HTTP 200 avec du HTML dans le corps : portail captif, proxy d'entreprise.
            raise LinearError("Réponse illisible : portail captif ?", path=name) from exc
        if errors := payload.get("errors"):
            message = "; ".join(str(entry.get("message") or "?") for entry in errors)[:300]
            raise LinearError(f"GraphQL : {message}", path=name)
        return payload.get("data") or {}

    def newest_page(self, size: int, cursor: str | None = None) -> dict:
        """Arguments de pagination qui ramènent les notifications les plus récentes.

        Linear ne dit pas dans quel sens il trie : quand c'est du plus ancien au plus récent,
        on remonte la liste par la fin. Sans cela, l'app afficherait fidèlement la boîte
        d'il y a trois ans.
        """
        if self.newest_first is False:
            return {"first": None, "last": size, "after": None, "before": cursor}
        return {"first": size, "last": None, "after": cursor, "before": None}

    def learn_order(self) -> bool:
        """Mesure le sens du tri, une fois, et le retient pour la durée du processus."""
        if self.newest_first is not None:
            return self.newest_first
        try:
            data = self.graphql(ORDER_QUERY, {}, "sens de tri")
        except LinearError:
            self.newest_first = True  # au pire, le comportement Relay le plus répandu
            return self.newest_first

        def newest(block) -> str:
            return max((node.get("updatedAt") or "" for node in ((block or {}).get("nodes") or [])), default="")

        head, tail = newest(data.get("head")), newest(data.get("tail"))
        self.newest_first = head >= tail
        return self.newest_first

    def probe(self) -> tuple[str, int | None]:
        """Empreinte de la boîte de réception, pour quelques points au lieu de plusieurs cents.

        L'empreinte porte aussi `readAt` : lire une notification depuis le téléphone ou depuis
        l'app doit faire tomber le compte ici aussi, pas seulement l'arrivée d'une nouvelle.
        """
        self.learn_order()
        page = self.newest_page(max(5, min(self.cfg.inbox_page_size, 50)))
        variables = {"first": page["first"], "last": page["last"]}
        if self.counts_unread:
            try:
                data = self.graphql(PROBE_QUERY, variables, "sonde")
            except LinearError as exc:
                if exc.kind != "erreur":
                    raise
                self.counts_unread = False
                data = self.graphql(PROBE_FALLBACK, variables, "sonde")
        else:
            data = self.graphql(PROBE_FALLBACK, variables, "sonde")
        nodes = ((data.get("notifications") or {}).get("nodes") or [])
        signature = "|".join(
            f"{node.get('id')}:{node.get('updatedAt')}:{node.get('readAt') or ''}:{node.get('archivedAt') or ''}"
            for node in nodes
            if node
        )
        return signature, data.get("notificationsUnreadCount")

    def fetch_inbox(
        self, wanted: int | None = None
    ) -> tuple[list[Note], Person | None, list[str], int | None, InboxView]:
        """Boîte de réception en entier, puis l'historique de ce qui en est sorti, et les réglages
        d'affichage de l'écran Inbox de Linear, lus au passage.

        Linear ne filtre pas sur `readAt`, mais il sait écarter les notifications rangées : la
        boîte se lit donc seule, jusqu'au bout. Lire les plus récentes de toutes jusqu'au compte
        de non-lues laissait tomber une notification lue et restée dans la boîte dès que
        cinquante autres l'avaient dépassée. L'historique ne sert qu'aux lignes rangées : il se
        filtre sur la date de rangement, la fenêtre de la section, puisque ranger ne touche pas
        `updatedAt` et qu'une notification ancienne rangée à l'instant serait au fond de la
        liste. Le plafond de pages existe pour ne pas dérouler une boîte de plusieurs années.

        `wanted` est le compte annoncé par la sonde, qui vient de le lire : le redemander
        coûterait une requête pour la même réponse.
        """
        self.learn_order()
        size = max(10, min(self.cfg.inbox_page_size, 100))
        if wanted is None and self.counts_unread:
            try:
                wanted = self.graphql("query { notificationsUnreadCount }", {}, "compte des non-lues").get(
                    "notificationsUnreadCount"
                )
            except LinearError as exc:
                if exc.kind in ("panne", "réseau", "quota", "refus"):
                    raise
                self.counts_unread = False
        found: dict[str, Note] = {}
        viewer: Person | None = None
        view: InboxView | None = None
        truncated: list[str] = []
        since = (datetime.now(timezone.utc) - timedelta(days=max(1, self.cfg.filed_days))).isoformat()
        filed = {"archivedAt": {"gt": since}}
        for archived in (False, True) if self.cfg.show_filed else (False,):
            cursor, more = None, False
            for _ in range(max(1, self.cfg.inbox_pages)):
                document = INBOX_QUERY if self.rich_inbox else INBOX_FALLBACK
                variables = {**self.newest_page(size, cursor), "archived": archived, "filter": filed if archived else None}
                try:
                    data = self.graphql(document, variables, "boîte de réception")
                except LinearError as exc:
                    if self.rich_inbox and exc.kind == "erreur":
                        # Un champ de présentation a disparu : on repart sans eux plutôt que de
                        # laisser la boîte inaccessible.
                        self.rich_inbox = False
                        data = self.graphql(INBOX_FALLBACK, variables, "boîte de réception")
                    else:
                        raise
                viewer = viewer or _person(data.get("viewer"))
                view = view or _view(data)
                block = data.get("notifications") or {}
                for note in (_note(node) for node in (block.get("nodes") or []) if node):
                    found.setdefault(note.id, note)
                page_info = block.get("pageInfo") or {}
                backward = self.newest_first is False
                more = bool(page_info.get("hasPreviousPage" if backward else "hasNextPage"))
                cursor = page_info.get("startCursor" if backward else "endCursor")
                if not more:
                    break
            if more:
                where = "rangées" if archived else "boîte de réception"
                truncated.append(f"{where} : {len(found)} notifications lues, les plus anciennes ignorées")
        notes = sorted(found.values(), key=lambda note: note.updated_at, reverse=True)
        unread = sum(1 for note in notes if note.unread and not note.archived)
        if wanted is not None and unread < wanted:
            truncated.append(f"{wanted} non-lues annoncées, {unread} lues dans la boîte")
        return notes, viewer, truncated, wanted, view or InboxView()

    def fetch_work(self, user_id: str | None, rows: int = 100) -> tuple[Work, list[str]]:
        """Mes tickets ouverts, jusqu'au plafond que Linear accepte.

        Le menu n'en montre qu'une poignée, mais la carte les dessine tous : s'arrêter à
        quarante en cachait trois sans le dire, les trois qui n'avaient pas bougé depuis le
        plus longtemps.
        """
        variables = work_variables(self.cfg, user_id, max(rows, self.cfg.mine_rows))
        data = self.graphql(WORK_QUERY, variables, "mes tickets")
        block = data.get("mine") or {}
        found = [issue for issue in (_issue(node, "mine") for node in (block.get("nodes") or [])) if issue]
        papers = [
            paper
            for paper in (_paper(node) for node in ((data.get("papers") or {}).get("nodes") or []))
            if paper
        ]
        truncated = ["mes tickets : la liste est écrêtée"] if (block.get("pageInfo") or {}).get("hasNextPage") else []
        return Work(mine=found, papers=papers), truncated

    def fetch_done(self, user_id: str | None) -> tuple[list[Issue], list[str]]:
        """Mes tickets clos, avec l'historique d'états qui dit par quelle main."""
        variables = done_variables(self.cfg, user_id)
        data = self.graphql(DONE_QUERY, variables, "tickets clôturés")
        block = data.get("done") or {}
        found = [
            issue
            for issue in (_issue(node, "done") for node in (block.get("nodes") or []))
            if issue and (not issue.open or issue.trashed)
        ]
        truncated = []
        if (block.get("pageInfo") or {}).get("hasNextPage"):
            truncated.append("clôturés : la fenêtre en contient plus que la liste")
        return found, truncated

    def fetch_viewer(self) -> Person | None:
        """Le propriétaire de la clé. La boîte de réception le donne déjà : c'est pour les
        cycles où on ne la lit pas, en « voir en tant que »."""
        document = "query Me { viewer { ...Who email } }" + WHO
        return _person(self.graphql(document, {}, "identité").get("viewer"))

    def fetch_people(self) -> list[Person]:
        """Membres actifs du workspace, les plus récemment vus d'abord."""
        data = self.graphql(PEOPLE_QUERY, {"n": MAX_PEOPLE}, "annuaire")
        found = [
            person
            for person in (_person(node) for node in ((data.get("users") or {}).get("nodes") or []))
            if person and not person.is_bot
        ]
        found.sort(key=lambda person: (person.name or person.display_name).lower())
        found.sort(key=lambda person: person.last_seen or EPOCH, reverse=True)
        return found

    def find_person(self, wanted: str) -> Person | None:
        """La personne désignée par un handle, un e-mail ou un nom, sans charger l'annuaire."""
        needle = wanted.strip()
        if not needle:
            return None
        document = (
            "query Find($who: UserFilter!) { users(first: 5, filter: $who) { nodes { ...Who email active app } } }"
            + WHO
        )
        variables = {
            "who": {
                "or": [
                    {"displayName": {"eqIgnoreCase": needle}},
                    {"email": {"eqIgnoreCase": needle}},
                    {"name": {"eqIgnoreCase": needle}},
                ]
            }
        }
        nodes = ((self.graphql(document, variables, "recherche de personne").get("users") or {}).get("nodes") or [])
        for node in nodes:
            person = _person(node)
            if person and person.answers_to(needle):
                return person
        return _person(nodes[0]) if nodes else None
