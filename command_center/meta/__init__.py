"""Meta analysis of a faction from tournament lists: which detachments, Force Dispositions and units
succeed, and the two most successful archetypes. No Qt in here: the Faction Review window
(command_center.ui.tools.faction_review) shows it, other tools and the command line can use it as well.

- lists:      a tournament list (EventList: its detachments, disposition, units and record); the lists
              pasted before the meta database (MetaStore: user_data/meta/<view>.json)
- reader:     a list as text (the GW app's or NewRecruit's export), read against UWUr's names
- metric:     success = share of the faction's wins, smoothed (popularity x relative win rate)
- archetypes: the lists grouped by detachment and units, each group summed up as one list
- server:     the app's own PostgreSQL, downloaded by the first update, run while the app does
- db:         the meta database: every result, the analysis as SQL (standings, tournament stats, months)
- update:     the one update: the database created if it isn't, then every source's new results
- sources:    what the sources share (their format, the factions matched)
- grimstat:   Grimstat's corpus (GitHub): every result of the BCP / Tabletop Herald events Listhammer
              collects, and the best ones' lists
- mhq:        MiniHeadQuarters: its 40k events' results and army lists, a page a second

Nothing is fetched from Listhammer itself."""
