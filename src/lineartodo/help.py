"""Panneau « Réglages et mode d'emploi » : le manuel complet, dans l'app.

Le texte est volontairement autoportant. Quelqu'un qui n'a jamais vu LinearTodo doit pouvoir
comprendre d'où viennent les informations, avec quelle clé, et comment tout se règle. Les
valeurs propres à l'installation (compte, origine de la clé, périmètre, chemins) y sont
injectées, pour que le panneau décrive la réalité et pas un exemple.
"""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

import objc
from Cocoa import (
    NSAttributedString,
    NSBackingStoreBuffered,
    NSBox,
    NSBoxSeparator,
    NSColor,
    NSFont,
    NSFontAttributeName,
    NSFontWeightRegular,
    NSFontWeightSemibold,
    NSForegroundColorAttributeName,
    NSMakeRect,
    NSMakeSize,
    NSMutableAttributedString,
    NSMutableParagraphStyle,
    NSObject,
    NSParagraphStyleAttributeName,
    NSScrollView,
    NSTextView,
    NSView,
    NSViewHeightSizable,
    NSViewMaxXMargin,
    NSViewMinYMargin,
    NSViewWidthSizable,
    NSWindowStyleMaskClosable,
    NSWindowStyleMaskResizable,
    NSWindowStyleMaskTitled,
)

from . import IDENTITY_TINT, settings
from .config import CONFIG_PATH, STATE_PATH, Config

# Deux volets : le formulaire tient dans une colonne étroite, le texte a besoin de largeur.
FORM_WIDTH = 380.0
DOC_WIDTH = 620.0
BAR_HEIGHT = 34.0
BAR_INSET = 14.0

TEXT = """
# LinearTodo

Ce qu'il te reste à faire sur Linear, dans la barre des menus. **Lecture seule** : aucune \
écriture sur Linear, aucune mutation GraphQL.

## Cette installation

- Compte observé : {identity}
- Clé fournie par : {key}
- Périmètre : {teams}
- Réglages : `{config}`
- État local : `{state}`
- Version {version}, code du {built}

## Clé et accès

Aucune clé n'est stockée par l'app. Elle en cherche une dans cet ordre, et s'arrête à la \
première trouvée.

- `api_key_command` : une commande qui imprime une clé
- le trousseau macOS, service `{service}`
- le fichier `{key_file}`
- `LINEAR_API_KEY`, sinon `LINEAR_TOKEN`

Le plus simple est de la coller dans le champ **Clé d'API** du formulaire, à gauche : ⌘V y \
fonctionne — cette fenêtre route elle-même les raccourcis d'édition, une app sans barre de menus \
n'en ayant pas d'autre moyen. Le bouton au bout du champ la range dans le trousseau, l'essaie \
aussitôt auprès de Linear, et le bandeau du bas dit ce qui s'est passé : le compte auquel elle \
donne accès, ou la raison du refus. La coche ne reste que si la clé a été acceptée. La lecture \
repart alors avec elle, sans relancer l'app ; le champ se vide après coup, et rien n'est écrit \
dans le fichier de réglages.

La clé personnelle se crée sur `linear.app/settings/account/security`. Elle porte tes droits, \
ni plus ni moins : un ticket d'une équipe privée que tu ne vois pas n'existe pas pour l'app.

## Sources

- **Boîte de réception** : `notifications`, la même liste que l'inbox de Linear. Chaque \
notification porte son `type`, sa `category`, son `readAt`, son `archivedAt`, son \
`snoozedUntilAt` et son `unsnoozedAt`, sa clé de regroupement (`groupingKey`), la personne qui \
l'a causée, et le ticket, le message ou le projet visé. La même requête lit les réglages \
d'affichage de l'écran Inbox (`userViewPreferences`, `priorityInboxEnabled`), sans coûter de \
requête de plus. \
Traiter une notification dans Linear l'archive. L'app lit donc la boîte seule, sans les \
archivées, jusqu'au bout : une notification lue mais gardée dans la boîte y reste visible même \
quand des dizaines d'autres l'ont dépassée. Puis, avec `includeArchived`, les notifications \
rangées dans la fenêtre de leur section, filtrées sur leur date de rangement : ranger ne change \
pas la date de mise à jour, et une notification ancienne rangée à l'instant serait sinon au fond \
de la liste. Linear ne sait pas filtrer sur « non lue » : le compte de \
non-lues qu'il annonce sert de contrôle. Le sens du tri n'étant pas documenté, il est mesuré \
une fois par lancement plutôt que supposé
- **Mes tickets** : une recherche `issues` — ce qui m'est assigné et n'est pas clos, avec son \
état, son échéance, sa priorité, son cycle et les tickets qui le bloquent
- **Tickets clos** : la même recherche une fois `completed` ou `canceled`, avec l'historique \
d'états. C'est la seule façon de savoir *qui* a clôturé, Linear n'exposant pas de `completedBy` — \
et cet historique se lit du plus récent au plus ancien, donc par `first`, pas par `last`
- **Annuaire** : `users`, pour le menu « voir en tant que », classé par dernière présence
- **Visages** : la photo de profil quand il y en a une, sinon les initiales sur la couleur que \
Linear attribue au compte. Cache disque de quatorze jours

## Rythme

Linear accorde 2 500 requêtes et 3 000 000 points de complexité par heure et par clé, et l'annonce \
dans ses en-têtes de réponse. Mesuré sur cette installation : 76 points pour la sonde, ~1 500 par page \
de la boîte, ~41 pour mes tickets, ~53 pour les clos, ~575 pour l'annuaire. \
Au rythme par défaut, le pire des cas tient autour de 400 requêtes et 280 000 points par heure.

- toutes les {refresh} s (`refresh_seconds`), une sonde lit le compte de non-lues et \
l'empreinte des dernières notifications. Empreinte identique, le cycle s'arrête là
- empreinte différente : lecture complète de la boîte
- toutes les {full} s au plus tard (`full_refresh_seconds`), lecture complète forcée. Un \
message lu depuis le téléphone ne change pas toujours l'échantillon de la sonde
- toutes les {work} s (`work_refresh_seconds`), mes tickets ; toutes les {done} s \
(`done_refresh_seconds`), les clôturés. Ils bougent moins vite et coûtent plus cher
- ⌘R relance tout, sans passer par la sonde
- sous 300 requêtes restantes, le rythme passe à 2 min et le menu le signale

Le menu se met à jour pendant qu'il est ouvert.

## Quand Linear répond mal

Un triangle d'avertissement apparaît en haut à gauche de la photo, et une section en tête du menu \
dit quelle source ne répond pas, depuis quand, et ce que cela fausse. Les deux comptes restent \
affichés dans leurs coins, le rouge en haut à droite et le bleu en bas à gauche : le triangle \
occupe le troisième coin, sans jamais en masquer un — c'est lui qui dit que les nombres datent.

Trois niveaux, du plus bénin au plus grave, à la couleur du triangle et au titre de la section :

- jaune, « données incomplètes » : rien n'est cassé chez Linear, mais l'app ne peut plus tout \
lire. Quota épuisé, clé refusée, ou personne observée introuvable
- orange, « Linear répond mal » : une source auxiliaire tombe en erreur serveur ou reste \
injoignable
- rouge, « Linear en panne » : la boîte de réception elle-même échoue

Linear ne publie pas d'API d'état : le niveau ne vient que de nos propres échecs, et chaque \
ligne ouvre `linearstatus.com` pour trancher. Une source auxiliaire qui tombe ne fait pas perdre \
le reste du cycle : la boîte reste affichée, et la dernière lecture connue est conservée.

## Sections

Quatre, et rien d'autre. L'app montre l'état de Linear, elle n'en déduit pas une seconde liste \
de travail à côté.

- **Ma boîte de réception** : ce que montre l'écran Inbox de Linear, dans son ordre — ce qui \
n'est pas rangé, lu ou non selon son réglage. Une ligne par sujet, comme dans Linear
- **Tickets qui me sont assignés** : ce qui n'est pas clos, du plus récemment bougé au plus \
dormant. Le visage est celui du créateur — l'assigné, c'est moi, il n'apprend rien
- **Notifications archivées** : celles qui ont été rangées dans Linear, ou dont le ticket est \
parti à la corbeille. Même fenêtre de lecture, même tri. Un ticket déjà porté plus haut n'y \
reparaît pas : c'est la règle d'une ligne par sujet
- **Tickets clos ou supprimés** : terminés, annulés, marqués en doublon ou supprimés, et par \
quelle main

**Un sujet, une ligne, une unité.** Linear regroupe dans sa boîte tous les événements d'un même \
ticket, et ceux d'un document fil de commentaires par fil : l'app reprend sa clé de regroupement, \
sinon les deux comptes ne se ressemblent plus. Une ligne vaut donc \
un, et sa pastille porte ce un : les lignes d'une section s'additionnent au nombre de son titre, \
et les sections au badge de la barre. Deux dans la pastille violette, ce sont deux lignes \
marquées d'un 1 violet — la somme se vérifie à l'œil, sans rien croire sur parole.

Le nombre d'événements, lui, se lit en pastille grise, et leur nature s'écrit dans les \
métadonnées : « commentaire, assignation ». Il ne compte dans aucun badge.

Le tri fait le travail des anciennes sections déduites : un ticket qui n'a pas bougé depuis des \
semaines tombe de lui-même au bas de « Mes tickets », et ce qui le retient — échéance dépassée, \
blocage, urgence — porte son étiquette rouge sur sa propre ligne.

## Règles

- la boîte de réception **est** la liste de ce qu'il reste à faire, et Linear la range en trois \
états : non lue, c'est chaud ; lue mais toujours dans la boîte, c'est à faire sans urgence ; \
rangée, c'est fait. Les deux premiers comptent, chacun dans sa pastille — **rouge** pour le \
chaud, **bleu** pour le tiède
- **lire n'est pas traiter** : une notification lue reste dans la boîte, donc à faire, et son \
sujet passe simplement du rouge au bleu. Ce qui l'éteint, c'est de la ranger dans Linear — l'app \
ne le fait jamais à ta place, elle le lit au cycle suivant
- un sujet qui porte à la fois du lu et du non-lu est rouge : il reste quelque chose à découvrir
- une notification rangée dans l'inbox de Linear est archivée, pas supprimée : elle quitte les \
deux comptes et reste dans l'historique, y compris si elle n'a jamais été ouverte
- un ticket parti à la corbeille emporte ses notifications hors des comptes, même celles que \
Linear laisse non lues : son compteur les additionne encore, sa boîte ne les montre plus, et \
leur lien n'ouvre plus rien. Elles finissent dans l'historique, marquées « ticket supprimé ». \
Seule l'annonce de la suppression reste dans la boîte, comme chez Linear
- une notification en sommeil (snooze) quitte la boîte jusqu'à son réveil, comme dans Linear, et \
y revient datée de son réveil ; la ligne prend cette date si elle la représente. Linear n'endort \
que les notifications déjà là : une nouvelle, arrivée pendant le sommeil, fait reparaître le sujet \
à sa propre date. Si Linear est réglé pour montrer le sommeil (« Show \
snoozed »), le sujet reste affiché avec l'heure de son réveil, sans compter dans aucune pastille
- les réglages d'affichage de l'Inbox de Linear font foi : « Show read » décoché, les \
notifications lues n'y paraissent plus ; « Show unread first », l'ordre inversé ou le tri par \
priorité changent l'ordre. Les onglets Priority et Other, dont l'API ne dit pas le filtre, et le \
rangement en rubriques ne se reproduisent pas : la boîte reste d'un seul tenant, et une ligne en \
tête de section le dit
- l'ordre de la boîte est celui de Linear : l'arrivée dans la boîte de la notification qui \
représente le sujet — sa création, ou son réveil —, la plus récente en tête. Elle se choisit \
d'abord parmi les non-lues : lire peut changer la date et le rang d'une ligne, vers le haut comme \
vers le bas
- dans la boîte, la notification qui représente un sujet est celle que Linear met en avant : la plus récente des \
non-lues, ou de toutes quand il n'en reste pas ; une mention de moins de trois jours passe devant, \
une réaction cède la place au premier autre événement. Elle donne le titre, la date et le lien
- ouvrir une ligne ne marque rien comme lu ici : c'est Linear qui le fait quand la page s'ouvre \
chez lui, et la ligne passe alors du rouge au bleu au cycle suivant. L'app n'écrit jamais
- dans un titre de section, un compte suivi d'un `+` est un plancher : la liste est écrêtée. La \
pastille de la barre ne porte jamais de `+` : à sa taille il ne se lirait pas, et il resterait \
allumé en permanence dès qu'une source est écrêtée. Quand Linear annonce plus de non-lues que sa \
boîte n'en a servi, le menu chiffre l'écart en bas ; les notifications sur ticket supprimé en \
sont retirées, sans quoi l'écart ne mènerait à rien
- un ticket ne paraît qu'une fois, dans sa catégorie la plus forte, celle qui vient le plus \
haut dans le menu : notifié, assigné et rangé, c'est un seul ticket et c'est sa notification \
qu'on lit d'abord
- une ligne qui compte n'est jamais escamotée par l'écrêtage : la boîte de réception n'est donc \
pas écrêtée, chacune de ses lignes comptant dans la pastille, et un compte que plus aucune ligne \
ne porte ne pourrait plus s'éteindre. Les sections informatives, elles, sont bornées ; si l'une \
de leurs lignes compte encore, elle est rattrapée en fin de section plutôt qu'escamotée
- la pastille compte des sujets, comme celle de Linear ; c'est le compteur de son API qui \
additionne des notifications : trois commentaires sur un même ticket y font 3, et 1 ici comme \
dans sa barre
- une note douce de vibraphone sonne à chaque notification non lue jamais entendue, reconnue à \
son identifiant et à sa date : un sujet nouveau, ou une nouvelle notification sur un sujet déjà \
compté, rouge ou bleu. Lire un sujet, qui passe du rouge au bleu, ne crée aucune notification \
non lue et ne sonne pas ; une ligne qui revient à l'identique se tait. La première lecture et le passage à une autre identité ne sonnent \
jamais. `sounds` la coupe, aussi depuis le menu **Sons**

## Une ligne

Visage de la personne concernée, ou l'icône de la section à défaut, surmonté du nombre de \
notifications. Toutes les vignettes font la même largeur, sinon les titres ne s'aligneraient \
plus d'une ligne à l'autre. Puis le titre du ticket. Puis des métadonnées constantes : \
identifiant, personne, délai, état, et un extrait du message. Puis l'équipe, le projet et le \
cycle. Les trois lignes s'ajustent à la même largeur. Dans les métadonnées, l'identifiant et le \
délai passent entiers. Les autres ne s'affichent que s'ils ont la place de leur plancher, ou de \
tout leur texte s'il est plus court, puis grandissent par ordre d'importance — origine, auteur, \
blocage, nature, extrait — jusqu'à leur plafond, et au-delà s'il reste de la place. La nature et \
l'extrait ne viennent qu'en complément, dans la place que les autres laissent, sans les rogner.

Le délai prend la couleur de la pastille de la ligne — rouge pour ce qui n'a pas été vu, bleu \
pour ce qui attend d'être traité — et reste gris sur une ligne qui ne compte rien. Les pastilles \
grises, elles, ne comptent jamais : elles disent le nombre d'événements du sujet et l'état du \
ticket.

Le deuxième renseignement d'une ligne dit toujours à qui appartient le visage : « notifié par » \
dans la boîte et son histoire, « créé par » dans mes tickets — l'assigné, c'est moi —, « terminé \
par », « annulé par » ou « supprimé par » dans l'histoire des tickets.

L'état d'un ticket est dessiné comme dans Linear, dans la couleur que Linear lui donne : anneau \
pointillé pour le backlog, anneau vide pour « à faire », anneau à moitié plein pour ce qui est \
commencé, disque coché pour ce qui est terminé, disque barré pour ce qui est annulé ou en \
doublon. Un ticket parti à la corbeille n'a pas d'état d'avancement : il porte une corbeille, \
dans le gris que Linear donne à ce qui est clos.

L'étiquette rouge dit l'état qui doit sauter aux yeux : `en retard`, `SLA`, `urgent`, `bloqué`.

Clic : ouvrir au bon endroit. **⌥** : masquer jusqu'à la prochaine activité, en local. **⌘** : \
copier le lien. **⌃** : copier l'identifiant, de quoi nommer une branche. Le point ● marque ce \
qui est arrivé depuis la dernière ouverture du menu.

## Raccourcis en tête de menu

Une ligne d'icônes est épinglée tout en haut, avant les sections. Elle reprend **les lignes du \
pied de menu** : mêmes icônes, même ordre, mêmes mots — actualiser, voir en tant que, lancer au \
démarrage, la carte des tickets, les réglages, quitter — plus « réafficher les éléments masqués » \
quand il y en a. Ces lignes restent en bas, écrites en entier ; en haut, elles sont à portée sans \
dérouler.

Chaque action a la place de son icône et de son libellé, et celle qu'un libellé court laisse \
libre va aux autres : un libellé n'est coupé que faute de place, net à la part suivante, et tous \
ceux qui le sont gardent la même largeur. Le survol pose une pastille sous la part \
visée, change le curseur en main et donne l'infobulle complète ; le clic l'éclaire un instant, \
sans quoi rien ne dirait qu'il a été pris. Celles qui basculent se colorent quand elles sont \
actives — le lancement au démarrage, et la carte quand sa fenêtre est déjà ouverte, auquel cas le \
clic la ramène au premier plan au lieu d'en ouvrir une seconde.

Le survol se lit par sondage de la position de la souris, vingt fois par seconde et seulement \
menu ouvert : dans un menu déroulé, les zones de suivi d'AppKit ne délivrent leur entrée qu'une \
fois sur deux.

Une limite à connaître : macOS ne sait pas épingler une ligne dans un menu déroulant. Quand le \
menu dépasse la hauteur de l'écran — c'est le cas dès quelques dizaines de lignes — il défile, et \
la barre défile avec lui. Ce qui reste atteignable partout, ce sont les raccourcis clavier : **⌘R** \
actualise, **⌘M** ouvre la carte, **⌘,** ouvre les réglages, **⌘Q** quitte, où qu'on en soit dans \
le défilement. Pour garder la barre sous les yeux, le levier est la longueur du menu : les réglages \
« Lignes de … » de chaque section.

## La carte des tickets

Menu **Carte des tickets** (⌘M). Une fenêtre à part, qui dessine ce qui t'est assigné au lieu de \
l'énumérer : une carte par ticket, et des flèches typées entre elles. Elle suit les lectures — \
chaque cycle la met à jour, sans la recadrer sous les yeux.

**Elle s'ouvre en grand**, à la taille de l'écran moins la barre des menus et le Dock, comme au \
double-clic sur une barre de titre. Pas en plein écran : elle reste une fenêtre parmi les autres, \
et rien ne disparaît. Redimensionnée, elle garde sa taille jusqu'à la fermeture.

**Le panneau de gauche liste tout ce que le plan dessine.** En haut, une recherche : elle porte \
sur le numéro, le titre, l'état, le projet, l'assigné et l'étiquette, accents et casse \
indifférents, et tous les mots tapés doivent tomber — « productisation backlog » ne garde que ce \
qui est les deux. Entrée emmène au premier de la liste. En dessous, le regroupement : par projet \
— dans l'ordre du plan, donc de faisabilité —, par état, par priorité, par ce qui retient le \
ticket, par dernier mouvement, par date de création, ou par numéro. Chaque intertitre porte le \
compte de son paquet ; chaque ligne porte le visage de son créateur, l'état, le numéro, la \
priorité, ce qui retient le ticket, le titre sur deux lignes, et à droite la valeur sur laquelle \
elle vient d'être triée — l'âge, ou la date de création —, colorée par paliers comme sur les \
cartes. Le filet rouge du bug y est aussi.

**Le bouton au bout du menu renverse l'ordre**, et la flèche montre le sens en cours. Le \
renversement va jusqu'au bout : les paquets s'inversent, et les lignes dans chacun — une liste \
qui se lirait dans deux sens à la fois ne voudrait rien dire.

**Un clic dans la liste amène la carte au centre du plan** et l'entoure de la couleur de l'app \
jusqu'au clic suivant sur le plan. Si le plan est trop réduit pour qu'on lise la carte en \
arrivant, il remonte d'abord à l'échelle où un titre se lit.

**Une carte.** En haut : le visage du créateur, le numéro, l'état — avec le rond de Linear et sa \
couleur — et la priorité, l'icône de Linear redessinée à ses cotes, dans une couleur qui monte \
avec l'urgence. En dessous, ce qui retient le ticket : « bloqué ×N » ou « autonome », puis son \
étiquette de type quand Linear en pose une — **Bug**, **Feature request**. Puis le titre, sur \
trois lignes au plus. En bas : le visage de l'assigné, les **pull requests** avec leur numéro et \
la couleur GitHub de leur état, et le temps écoulé depuis le dernier changement d'état.

**Un ticket qui attend une décision produit porte une gélule « arbitrage »**, en orange, sur la \
même ligne que « bloqué » et « autonome ». Elle paraît dès que la description appelle le product \
owner — « À ARBITRER PRODUCT OWNER », « A CONFIRMER PAR PRODUCT OWNER », « à valider avec le \
Product Owner » —, casse, accents, ponctuation et gras indifférents, et compte les occurrences \
quand il y en a plusieurs. Une phrase qui ne fait que parler du product owner n'en déclenche pas : \
il faut un verbe de décision. Elle ne retire pas « autonome » : un ticket peut fort bien n'attendre \
aucun autre ticket et partir dès que la réponse tombe — c'est justement ce qu'on veut voir.

**« autonome » et « bloqué » ne regardent pas l'état du ticket**, seulement ce qui l'attend. Bloqué \
tant qu'un autre ticket le retient, qu'il soit à faire, en cours ou en revue. Autonome quand rien ne \
le retient et qu'aucun sous-ticket ouvert ne lui reste — un parent ne se clôt pas avant ses enfants. \
Entre les deux, une carte sans gélule : elle attend ses propres sous-tickets. Sur un périmètre de \
vingt-sept tickets, ça donne dix autonomes, treize bloqués et quatre parents en attente.

**Les documents structurants sont sur la carte.** Une note technique, une spécification, un \
compte rendu : dès qu'un document Linear pend à un de tes tickets ou au projet d'un de tes \
tickets, il prend une carte à lui — fond indigo, mention « DOCUMENT », son titre et la date de sa \
dernière modification — posée juste à gauche de ce qu'elle documente, reliée par une flèche en \
pointillés fins marquée « documente ». Un clic l'ouvre dans Linear. Une note dont la cible n'est \
pas sur la carte n'est pas dessinée : elle n'apprendrait rien.

**Le filet de gauche est rouge pour un bug**, et rien d'autre : c'est la seule chose qu'on veut \
repérer de loin, sans lire. Le reste se lit de près, sur les gélules.

**Le temps se colore** par paliers — le jour, trois jours, la semaine, le mois, le trimestre — du \
gris au rouge, en glissant entre deux paliers. Il compte depuis le dernier mouvement du ticket, \
pas depuis sa création : c'est ce qui dit s'il avance. Linear ne donne pas cette date, elle se \
lit dans l'historique du ticket.

**Trois flèches, trois familles**, rappelées par le bandeau du bas. Le trait plein descend du bas \
d'un parent vers le haut de son enfant. Les tirets vont d'un projet à ses tickets, dans la couleur \
du projet. Les pointillés rouges, marqués « bloque », partent toujours du flanc droit et arrivent \
toujours sur le flanc gauche — même quand la cible est à gauche, parce qu'une famille de flèche se \
reconnaît à l'endroit d'où elle part.

**Aucune flèche ne passe sous une carte.** Les cartes se posent sur une grille : les gouttières \
verticales et les bandes horizontales sont donc libres partout, et les flèches n'empruntent \
qu'elles. Quatre ancrages par bord, attribués dans l'ordre des cibles, évitent qu'elles partent du \
même point ; deux tracés qui longent la même réserve prennent des voies différentes.

**Les frères sont rangés dans l'ordre où le travail peut se faire** : ce qui débloque avant ce qui \
est bloqué, par tri topologique des blocages du groupe. Sans blocage connu, le numéro tranche — \
c'est l'ordre dans lequel le sujet a été découpé. Une boucle de blocages ne fait pas tourner le \
tri en rond : on prend le plus petit numéro et on avance.

**Sous le pointeur** : une carte s'entoure de la couleur de l'app, ses voisines s'éclaircissent, \
ses flèches ressortent et les autres s'effacent ; une flèche frôlée s'épaissit et isole les deux \
cartes qu'elle relie ; une gélule de PR s'affirme et se cercle, parce qu'elle mène ailleurs — un \
clic dessus ouvre la PR sur GitHub, un clic ailleurs sur la carte ouvre le ticket dans Linear. Le \
curseur suit : main ouverte pour déplacer, main fermée pendant le déplacement, doigt sur ce qui \
s'ouvre.

**La carte montre tout ce qui t'est assigné et n'est pas clos**, backlog compris et sans \
condition : un sous-ticket resté en backlog manquait au plan sans qu'on sache pourquoi. Le réglage \
« Backlog dans le menu », activé par défaut, ne gouverne que la section du menu.

**Le plan** se lit de haut en bas : un couloir par projet — le plus chargé d'abord — puis les \
tickets sans projet. Un parent absent de la liste garde sa place en carte pointillée, et un ticket \
sans projet qui bloque un ticket de projet rejoint son couloir.

Se déplacer : glisser à la souris, ou la molette. Zoomer : ⌘ et molette, pincer, ⌘+ et ⌘-. **⌘0** \
recadre. Les tickets sortis du cadre se comptent en pastilles posées sur le bord, là où la droite \
qui va du centre de la fenêtre vers la carte coupe ce bord, avec un chevron qui dit vers où ils \
sont partis. Elles sont rouges quand elles n'annoncent que des bugs, grises dès qu'elles mélangent. \
Cliquer une pastille amène ce groupe au centre. La somme des pastilles vaut toujours le nombre de \
cartes hors cadre.

## Voir en tant que

Les membres du workspace, les plus récemment vus en tête, avec leur statut Linear s'ils en ont \
posé un. La clé ne change pas, seules les recherches changent.

La boîte de réception, elle, est celle de la clé : **elle n'existe pas pour un collègue**, et \
Linear n'a aucune API pour la lire à sa place. Le menu le dit alors, la pastille rouge tombe à \
zéro, et ce qui reste est tout ce qui se déduit de ses tickets — ce qui l'attend, ce qui le \
bloque, ce qu'il a clôturé, et les messages restés sans sa réponse. C'est la réponse à « où en \
est un collègue », pas à « qu'a-t-il à lire ».

Les éléments masqués sont mémorisés par identité.

## Réglages

À gauche. Chaque champ est écrit dans `{config}`, relu à chaud : l'enregistrement suffit, sans \
redémarrage. Le fichier se complète seul quand une option apparaît.

**Chaque ligne s'enregistre seule.** Tant qu'elle vaut ce qui est sur le disque, elle ne porte \
rien. Modifiée, un bouton paraît au bout de son champ, et la valeur enregistrée se rappelle en \
dessous — c'est ce qu'on s'apprête à remplacer. Enregistrée, un trait vert passe sous le champ et \
une coche reste à sa place, jusqu'à la modification suivante : on voit d'un coup d'œil ce qui est \
en attente et ce qui vient d'être écrit. Le second bouton, à gauche, revient à la valeur \
d'origine, et le bandeau du bas répète en clair ce qui a été écrit.

Rien ne se garde d'une fois sur l'autre : à l'ouverture, la fenêtre montre le fichier, jamais un \
brouillon abandonné. Les raccourcis d'édition — ⌘X, ⌘C, ⌘V, ⌘A, ⌘Z — fonctionnent dans les \
champs : une app d'accessoire n'a pas de menu Édition, donc cette fenêtre les route elle-même, \
sans quoi macOS ne les enverrait nulle part.

## Diagnostic

- `{status}` : ce que la barre affiche, avec la géométrie réelle de l'élément
- `{errors}` : les pannes et leur pile
- une seule instance à la fois. Sans donnée fraîche, l'icône passe en alerte et le pied du menu \
affiche « figé depuis »
- `python -m lineartodo --print` en texte, `--as <personne>` pour la vue d'un collègue

## La couleur de l'app

LinearTodo est **bleu**, GitTodo est **violet** : deux icônes voisines dans la barre, la même \
mise en page et le même vocabulaire dans les menus, il faut bien un signe pour savoir laquelle \
parle. Cette couleur ne dit rien de l'état, seulement *qui* affiche.

On la trouve à quatre endroits : l'anneau du prochain cycle et le compteur animé qui le \
remplace, le compte secondaire, les titres de section — icône et texte — et les titres de cette \
fenêtre. Le rouge, lui, reste au rouge : c'est de l'urgence, pas une identité. Et la section des \
pannes garde la couleur de son niveau, jaune, orange ou rouge : là, l'alerte passe devant \
l'identité.

## Icône de la barre

Deux comptes, deux coins, une seule source : la boîte de réception. La pastille **rouge**, en \
haut à droite, est ce qui n'a pas encore été vu — à faire tout de suite. La pastille **bleue**, \
en bas à gauche, est ce qui a été vu et attend toujours d'être traité — à faire, sans urgence. \
Leur somme est le contenu de la boîte ; ranger une notification dans Linear la retire des deux.

Par défaut, la photo de l'identité observée, la pastille rouge, et un anneau qui se remplit dans \
le sens horaire jusqu'au prochain cycle. L'anneau s'efface pendant une lecture, où le compteur \
animé prend le relais ; il continue de tourner quand une source ne répond plus, puisqu'un nouvel \
essai est justement ce qu'on attend. `show_refresh_ring` l'éteint. `badge_style` accepte aussi `count`, `icon_count` et `icon`, plus \
étroits quand la barre des menus est saturée. ⌘-glisser l'icône vers la droite la met à l'abri \
des masquages de macOS.
"""

def built_at() -> str:
    """Date du code réellement exécuté, pour repérer un bundle installé resté en arrière.

    Le numéro de version ne bouge pas à chaque modification : une copie périmée afficherait la
    même. La date des sources chargées, elle, la trahit.
    """
    stamps = [source.stat().st_mtime for source in Path(__file__).parent.glob("*.py")]
    return datetime.fromtimestamp(max(stamps)).strftime("%d/%m/%Y à %H:%M") if stamps else "inconnue"


def document(context: dict) -> str:
    from . import VERSION
    from .linear import KEY_FILE, KEYCHAIN_SERVICE

    cfg = Config.load()
    identity = context.get("identity") or "inconnu"
    viewer = context.get("viewer") or "inconnu"
    teams = ", ".join(context.get("teams") or []) or "toutes les équipes que la clé voit"
    return TEXT.format(
        identity=f"@{identity}" + (f", observé avec la clé de @{viewer}" if identity != viewer else ""),
        key=context.get("key") or "aucune clé trouvée",
        teams=teams,
        config=CONFIG_PATH,
        state=STATE_PATH,
        status=STATE_PATH.with_name("status.json"),
        errors=STATE_PATH.with_name("errors.log"),
        key_file=KEY_FILE,
        service=KEYCHAIN_SERVICE,
        version=VERSION,
        built=built_at(),
        refresh=cfg.refresh_seconds,
        full=cfg.full_refresh_seconds,
        work=cfg.mine_refresh_seconds,
        done=cfg.closed_refresh_seconds,
    )


BULLET = "•   "
_INLINE = re.compile(r"(\*\*[^*]+\*\*|`[^`]+`)")


def _style(before: float = 0.0, indent: float = 0.0) -> NSMutableParagraphStyle:
    style = NSMutableParagraphStyle.alloc().init()
    style.setParagraphSpacingBefore_(before)
    style.setParagraphSpacing_(2.0)
    style.setLineSpacing_(2.0)
    if indent:
        style.setHeadIndent_(indent)
    return style


def _inline(line: str, size: float, weight: float, colour, style) -> NSMutableAttributedString:
    """Rend une ligne en gérant **gras** et `code`, le reste étant du texte courant."""
    out = NSMutableAttributedString.alloc().init()
    for piece in _INLINE.split(line):
        if not piece:
            continue
        font = NSFont.systemFontOfSize_weight_(size, weight)
        shade = colour
        if piece.startswith("**") and piece.endswith("**"):
            piece, font = piece[2:-2], NSFont.systemFontOfSize_weight_(size, NSFontWeightSemibold)
        elif piece.startswith("`") and piece.endswith("`"):
            piece = piece[1:-1]
            font = NSFont.monospacedSystemFontOfSize_weight_(size - 1.0, NSFontWeightRegular)
            shade = NSColor.secondaryLabelColor()
        out.appendAttributedString_(
            NSAttributedString.alloc().initWithString_attributes_(
                piece,
                {
                    NSFontAttributeName: font,
                    NSForegroundColorAttributeName: shade,
                    NSParagraphStyleAttributeName: style,
                },
            )
        )
    return out


def _identity():
    """Couleur de l'app, pour que la fenêtre se reconnaisse avant même d'être lue."""
    return getattr(NSColor, IDENTITY_TINT)()


def render(document_text: str) -> NSMutableAttributedString:
    body = NSMutableAttributedString.alloc().init()
    for raw in document_text.strip("\n").split("\n"):
        line = raw.rstrip()
        if not line:
            continue
        if line.startswith("# "):
            piece = _inline(line[2:], 22.0, NSFontWeightSemibold, _identity(), _style(2.0))
        elif line.startswith("## "):
            piece = _inline(line[3:], 15.0, NSFontWeightSemibold, _identity(), _style(22.0))
        elif line.startswith("### "):
            piece = _inline(line[4:], 12.5, NSFontWeightSemibold, NSColor.labelColor(), _style(14.0))
        elif line.startswith("- "):
            piece = _inline(BULLET + line[2:], 12.0, NSFontWeightRegular, NSColor.labelColor(), _style(3.0, 20.0))
        else:
            piece = _inline(line, 12.0, NSFontWeightRegular, NSColor.labelColor(), _style(8.0))
        body.appendAttributedString_(piece)
        body.appendAttributedString_(NSAttributedString.alloc().initWithString_("\n"))
    return body


class Panel(NSObject):
    """Fenêtre unique : le mode d'emploi à droite, les réglages modifiables à gauche.

    Chaque ligne s'enregistre pour elle-même, au bout de son champ : rien n'attend un bouton
    lointain, et ce qui est écrit se voit là où on vient de le taper.
    """

    def initWithContext_(self, context):
        self = objc.super(Panel, self).init()
        if self is None:
            return None
        self.status = None
        self.form = settings.SettingsForm.alloc().initWithConfig_origin_onMessage_(
            Config.load(), context.get("key") or "", self.tell
        )
        self.form.apply_key = context.get("apply_key")
        self.window = self._window(context)
        return self

    @objc.python_method
    def refresh(self, context: dict) -> None:
        """Reprend le disque et le contexte à chaque ouverture.

        Une fenêtre gardée en mémoire montrerait sinon l'état de la dernière fois : les valeurs
        d'alors, et un brouillon jamais enregistré. On veut l'inverse — ce qui est enregistré,
        et rien d'autre.
        """
        self.form.apply_key = context.get("apply_key") or self.form.apply_key
        self.form.origin = context.get("key") or self.form.origin
        if self.form.secret is not None:
            self.form.secret.setPlaceholderString_(self.form.origin or "aucune clé trouvée")
        self.form.reload()
        self.tell("")

    @objc.python_method
    def tell(self, message: str, trouble: bool = False) -> None:
        """Écrit dans le bandeau ce que la dernière action a produit."""
        if self.status is None:
            return
        self.status.setStringValue_(message)
        self.status.setTextColor_(NSColor.systemRedColor() if trouble else _identity())

    def windowWillClose_(self, notification):
        # Ce qui n'a pas été enregistré est perdu, et c'est voulu : à la réouverture, la fenêtre
        # doit montrer ce qui est sur le disque, pas un brouillon d'il y a trois jours.
        _ALIVE.pop("panel", None)

    @objc.python_method
    def _window(self, context: dict):
        frame = NSMakeRect(0, 0, FORM_WIDTH + DOC_WIDTH, 760)
        window = settings.EditableWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            frame,
            NSWindowStyleMaskTitled | NSWindowStyleMaskClosable | NSWindowStyleMaskResizable,
            NSBackingStoreBuffered,
            False,
        )
        window.setTitle_("LinearTodo, mode d'emploi et réglages")
        window.setReleasedWhenClosed_(False)
        window.setMinSize_(NSMakeSize(FORM_WIDTH + 320, 420))
        window.setDelegate_(self)

        content = NSView.alloc().initWithFrame_(frame)
        width, height = frame.size.width, frame.size.height
        bar = NSView.alloc().initWithFrame_(NSMakeRect(0, height - BAR_HEIGHT, width, BAR_HEIGHT))
        bar.setAutoresizingMask_(NSViewWidthSizable | NSViewMinYMargin)
        where = settings._label(
            str(CONFIG_PATH),
            NSMakeRect(BAR_INSET, 9.0, width - 2 * BAR_INSET - 40.0, 16.0),
            10.0,
            NSFontWeightRegular,
            NSColor.tertiaryLabelColor(),
        )
        where.setFont_(NSFont.monospacedSystemFontOfSize_weight_(9.5, NSFontWeightRegular))
        where.setFrame_(NSMakeRect(BAR_INSET, 9.0, 300.0, 16.0))
        # Largeur figée : sans cela le chemin s'étire avec la fenêtre et passe sous le message.
        where.setAutoresizingMask_(0)
        bar.addSubview_(where)
        self.status = settings._label(
            "",
            NSMakeRect(BAR_INSET + 310.0, 9.0, width - BAR_INSET * 2 - 310.0, 16.0),
            10.5,
            NSFontWeightSemibold,
            _identity(),
        )
        bar.addSubview_(self.status)
        content.addSubview_(bar)
        content.addSubview_(
            _rule(NSMakeRect(0, height - BAR_HEIGHT, width, 1.0), NSViewWidthSizable | NSViewMinYMargin)
        )

        body_height = height - BAR_HEIGHT
        left = _scroller(NSMakeRect(0, 0, FORM_WIDTH, body_height))
        left.setAutoresizingMask_(NSViewHeightSizable | NSViewMaxXMargin)
        left.setDocumentView_(self.form.build(FORM_WIDTH - 15.0))
        content.addSubview_(left)

        doc = NSTextView.alloc().initWithFrame_(NSMakeRect(0, 0, width - FORM_WIDTH, body_height))
        doc.setEditable_(False)
        doc.setSelectable_(True)
        doc.setDrawsBackground_(False)
        doc.setTextContainerInset_(NSMakeSize(22.0, 22.0))
        doc.setHorizontallyResizable_(False)
        doc.setAutoresizingMask_(NSViewWidthSizable)
        doc.textContainer().setWidthTracksTextView_(True)
        doc.textStorage().setAttributedString_(render(document(context)))
        right = _scroller(NSMakeRect(FORM_WIDTH, 0, width - FORM_WIDTH, body_height))
        right.setAutoresizingMask_(NSViewWidthSizable | NSViewHeightSizable)
        right.setDocumentView_(doc)
        content.addSubview_(right)
        content.addSubview_(
            _rule(NSMakeRect(FORM_WIDTH - 1, 0, 1.0, body_height), NSViewHeightSizable | NSViewMaxXMargin)
        )

        window.setContentView_(content)
        window.center()
        return window


def _rule(box, mask):
    """Filet de séparation : sans lui, les deux volets et le bandeau flottent sans limite."""
    line = NSBox.alloc().initWithFrame_(box)
    line.setBoxType_(NSBoxSeparator)
    line.setAutoresizingMask_(mask)
    return line


def _scroller(box):
    scroll = NSScrollView.alloc().initWithFrame_(box)
    scroll.setHasVerticalScroller_(True)
    scroll.setAutohidesScrollers_(True)
    scroll.setDrawsBackground_(False)
    return scroll


# Le contrôleur doit survivre à l'appel : sans cette référence, il serait ramassé et les boutons
# n'auraient plus de cible.
_ALIVE: dict = {}


def panel(context: dict):
    """Fenêtre du mode d'emploi et des réglages, créée à la demande, relue à chaque ouverture."""
    live = _ALIVE.get("panel")
    if live is None:
        live = Panel.alloc().initWithContext_(context)
        _ALIVE["panel"] = live
    else:
        live.refresh(context)
    return live
