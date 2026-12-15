"""Meta analysis of a faction from tournament lists: which detachments, Force Dispositions and units
succeed, and the two most successful archetypes. No Qt in here: the Faction Review window
(command_center.ui.tools.faction_review) shows it, other tools and the command line can use it as well.

- lists:      a tournament list (EventList: its detachment, disposition, units and record) and the
              store of them, one JSON file per faction view in user_data/meta/
- reader:     a list pasted as text (the GW app's or NewRecruit's export), read against UWUr's names
- metric:     success = share of the faction's wins, smoothed (popularity x relative win rate)
- archetypes: the lists grouped by detachment and units, each group summed up as one list

The lists come from the user: they browse the tournament results (Listhammer...) and paste each list
with its record. Nothing here fetches anything."""
