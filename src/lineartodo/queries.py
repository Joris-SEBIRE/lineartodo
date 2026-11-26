"""Requêtes Linear : la boîte de réception, mes tickets, et l'annuaire du workspace.

Les filtres ne sont pas écrits ici mais passés en variables (`IssueFilter`), pour qu'un
changement de périmètre ou de personne observée ne demande pas un second document.
"""

# Les notifications traitées dans l'inbox de Linear sont archivées, pas supprimées : sans
# `includeArchived`, la boîte ne rend que ce qui reste à traiter et l'historique est vide. La
# lecture passe `$archived` : sans, pour tenir toute la boîte ; avec, filtrée sur la date de
# rangement, pour l'historique.
INCLUDE_ARCHIVED = "includeArchived: true"

# Dans quel sens Linear pagine ses notifications. Rien ne le dit dans le schéma, et se
# tromper afficherait les plus vieilles au lieu des plus fraîches : une requête, une fois par
# lancement, tranche la question au lieu de la supposer.
ORDER_QUERY = """
query Order {
  head: notifications(first: 2, includeArchived: true, orderBy: updatedAt) { nodes { updatedAt } }
  tail: notifications(last: 2, includeArchived: true, orderBy: updatedAt) { nodes { updatedAt } }
}
"""

# Sonde : le compte de non-lues annoncé par Linear, et de quoi savoir si la boîte a bougé.
# Quelques points de complexité, contre plusieurs centaines pour la lecture complète.
PROBE_QUERY = """
query Probe($first: Int, $last: Int) {
  notificationsUnreadCount
  notifications(first: $first, last: $last, includeArchived: true, orderBy: updatedAt) {
    nodes { id updatedAt readAt archivedAt }
  }
}
"""

# Même sonde, sans le compte : `notificationsUnreadCount` est marqué interne par Linear, donc
# susceptible de disparaître. Le jour où il refuse, l'app garde une sonde qui marche.
PROBE_FALLBACK = """
query ProbeLight($first: Int, $last: Int) {
  notifications(first: $first, last: $last, includeArchived: true, orderBy: updatedAt) {
    nodes { id updatedAt readAt archivedAt }
  }
}
"""

WHO = """
fragment Who on User {
  id displayName name avatarUrl avatarBackgroundColor initials
}
"""

# Un message : le corps, qui l'a écrit, ce qu'il cite, et les réactions posées dessus.
# `quotedText`
# est ce que Linear enregistre quand on répond en citant : la citation n'est pas à deviner
# dans le corps du message, elle est donnée.
WORD = """
fragment Word on Comment {
  id url body createdAt resolvedAt quotedText parentId
  parent { id user { id displayName isMe } }
  user { ...Who isMe app }
  botActor { name }
  reactions { emoji user { displayName isMe } }
}
"""

TASK = """
fragment Task on Issue {
  id identifier title description url priority estimate dueDate trashed branchName
  createdAt updatedAt startedAt triagedAt completedAt canceledAt snoozedUntilAt slaBreachesAt
  state { name type color }
  team { key name }
  assignee { ...Who }
  creator { ...Who }
  project { id name color }
  projectMilestone { name }
  cycle { number name }
  # Le parent et les enfants portent la carte des tickets : de quoi dessiner le parent même
  # quand il n'est pas assigné, et compter les enfants qui, eux, ne le sont pas forcément.
  # Le groupe de l'étiquette porte le sens : « Type » distingue un bug d'une évolution.
  labels(first: 8) { nodes { name color parent { name } } }
  # Les PR arrivent en pièces jointes GitHub ; `metadata` porte le numéro et l'état.
  attachments(first: 6) { nodes { url sourceType metadata } }
  parent { identifier title url state { type color } }
  children(first: 20) { nodes { identifier } }
  inverseRelations(first: 6) {
    nodes { type issue { identifier title state { type } assignee { displayName } } }
  }
  # Linear n'expose pas de date de dernier changement d'état : seul l'historique la porte.
  # Vingt-cinq entrées suffisent — au-delà, les tickets qui n'en ont pas restent les mêmes.
  history(first: 25) { nodes { createdAt toState { type } } }
}
"""

# Réglages d'affichage de l'écran Inbox de Linear : ce qu'il montre (lues, en sommeil) et dans
# quel ordre. Ils voyagent avec la lecture de la boîte, pour ne coûter aucune requête de plus.
VIEW = """
  userViewPreferences(viewType: inbox) {
    preferences { showReadItems showSnoozedItems showUnreadItemsFirst inboxViewOrdering inboxViewGrouping }
  }
"""

INBOX_QUERY = (
    """
query Inbox(
  $first: Int, $last: Int, $after: String, $before: String, $archived: Boolean, $filter: NotificationFilter
) {
  viewer { ...Who email }
  userSettings { priorityInboxEnabled }"""
    + VIEW
    + """
  notifications(
    first: $first, last: $last, after: $after, before: $before
    includeArchived: $archived, filter: $filter, orderBy: updatedAt
  ) {
    pageInfo { hasNextPage endCursor hasPreviousPage startCursor }
    nodes { ...Note }
  }
}
fragment Note on Notification {
  id type category createdAt updatedAt readAt archivedAt snoozedUntilAt unsnoozedAt groupingKey
  title subtitle url
  actor { ...Who }
  botActor { name avatarUrl }
  ... on IssueNotification {
    reactionEmoji
    team { key name }
    issue { ...Brief }
    comment { ...Word }
    parentComment { id user { id displayName isMe } }
  }
  ... on ProjectNotification {
    project { id name url }
    projectUpdate { id url }
    comment { ...Word }
  }
  ... on InitiativeNotification {
    initiative { id name url }
    comment { ...Word }
  }
  ... on DocumentNotification { documentId commentId parentCommentId }
  ... on PostNotification { postId }
  ... on CustomerNotification { customer { id name url } }
  ... on CustomerNeedNotification { relatedIssue { ...Brief } }
}
fragment Brief on Issue {
  id identifier title url priority dueDate updatedAt completedAt canceledAt slaBreachesAt trashed
  state { name type color }
  team { key name }
  assignee { ...Who }
  project { name }
  cycle { number name }
}
"""
    + WHO
    + WORD
)

# Mes tickets ouverts. Une seule recherche : ce qui m'est assigné et qui n'est pas clos.
WORK_QUERY = (
    """
query Work($mine: IssueFilter!, $assigned: IssueFilter!, $n: Int!) {
  mine: issues(filter: $mine, first: $n, orderBy: updatedAt) {
    pageInfo { hasNextPage } nodes { ...Task }
  }
  # Les documents structurants : ceux qui pendent à un de mes tickets, ou au projet d'un de mes
  # tickets. Le filtre imbriqué ne prend pas de clause d'état — avec elle, Linear ne rend rien —
  # d'où `$assigned`, qui ne dit que « assigné à moi ».
  papers: documents(
    first: 30, orderBy: updatedAt
    filter: { or: [{ issue: $assigned }, { project: { issues: { some: $assigned } } }] }
  ) {
    nodes {
      id title url updatedAt
      creator { ...Who }
      issue { identifier }
      project { id }
    }
  }
}
"""
    + TASK
    + WHO
)

# Tickets sortis du périmètre ouvert. `history` donne la main qui a clôturé : Linear n'expose
# pas de `completedBy`, seul l'historique dit qui a bougé l'état.
DONE_QUERY = (
    """
query Done($done: IssueFilter!, $n: Int!) {
  done: issues(filter: $done, first: $n, orderBy: updatedAt, includeArchived: true) {
    pageInfo { hasNextPage }
    nodes {
      ...Ending
      # `history` est trié du plus récent au plus ancien : `first` prend les dernières
      # transitions, `last` prendrait celles de la création du ticket.
      history(first: 8) { nodes { createdAt actor { ...Who } botActor { name } toState { name type } } }
    }
  }
}
fragment Ending on Issue {
  id identifier title url priority dueDate trashed
  createdAt updatedAt startedAt completedAt canceledAt
  state { name type color }
  team { key name }
  assignee { ...Who }
  creator { ...Who }
  project { name }
  cycle { number name }
}
"""
    + WHO
)

# Même lecture, sans les champs que Linear marque internes (`title`, `subtitle`, `url`,
# `category`, `groupingKey`, `priorityInboxEnabled`). Ils rendent le menu plus fidèle à l'app,
# mais l'app doit survivre au jour où ils disparaissent : le titre se reconstruit alors depuis le
# ticket, la nature depuis le seul `type`, l'URL depuis le ticket ou le message, et le sujet
# d'une ligne depuis le ticket ou le fil visé.
INBOX_FALLBACK = (
    """
query InboxLean(
  $first: Int, $last: Int, $after: String, $before: String, $archived: Boolean, $filter: NotificationFilter
) {
  viewer { ...Who email }"""
    + VIEW
    + """
  notifications(
    first: $first, last: $last, after: $after, before: $before
    includeArchived: $archived, filter: $filter, orderBy: updatedAt
  ) {
    pageInfo { hasNextPage endCursor hasPreviousPage startCursor }
    nodes { ...Note }
  }
}
fragment Note on Notification {
  id type createdAt updatedAt readAt archivedAt snoozedUntilAt unsnoozedAt
  actor { ...Who }
  botActor { name avatarUrl }
  ... on IssueNotification {
    reactionEmoji
    team { key name }
    issue { ...Brief }
    comment { ...Word }
    parentComment { id user { id displayName isMe } }
  }
  ... on ProjectNotification { project { id name url } comment { ...Word } }
  ... on InitiativeNotification { initiative { id name url } comment { ...Word } }
  ... on DocumentNotification { documentId commentId parentCommentId }
  ... on CustomerNeedNotification { relatedIssue { ...Brief } }
}
fragment Brief on Issue {
  id identifier title url priority dueDate updatedAt completedAt canceledAt slaBreachesAt trashed
  state { name type color }
  team { key name }
  assignee { ...Who }
  project { name }
  cycle { number name }
}
"""
    + WHO
    + WORD
)

PEOPLE_QUERY = (
    """
query People($n: Int!) {
  users(first: $n, filter: { active: { eq: true } }, orderBy: updatedAt) {
    nodes { ...Who email active app guest lastSeen statusEmoji statusLabel }
  }
}
"""
    + WHO
)
