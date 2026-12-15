"""Word lists that separate subject terms from the prose around them."""

# Function words. A heading never starts or ends with one, and none is a heading by itself.
STOP = frozenset("""
a about above across after afterwards again against all almost alone along already also although always am among
amongst an and another any anybody anyhow anyone anything anyway anywhere are aren't around as at away back be
became because become becomes been before beforehand behind being below beside besides between beyond both but by
can can't cannot could couldn't did didn't do does doesn't doing don't done down during each either else elsewhere
enough etc even ever every everybody everyone everything everywhere few for from further had hadn't has hasn't have
haven't having he hence her here hers herself him himself his how however i i'd i'll i'm i've ie eg if in indeed
instead into is isn't it it's its itself just least less let let's like likewise many may maybe me meanwhile might
mine more moreover most mostly much must my myself namely neither never nevertheless next no nobody none nor not
nothing now nowhere of off often on once one ones only onto or other others otherwise ought our ours ourselves out
over own per perhaps quite rather really same shall she should shouldn't since so some somebody somehow someone
something sometimes somewhat somewhere still such than that that's the their theirs them themselves then thence
there there's thereafter thereby therefore these they they're this those though through throughout thus to
together too toward towards under unless until up upon us very via was wasn't we we'll we're we've well were
weren't what whatever when whenever where whereas wherever whether which while who whoever whom whose why will
with within without won't would wouldn't yes yet you you'll you're you've your yours yourself yourselves
""".split())

# Function words that may sit inside a term: "chain of custody", "man in the middle".
CONNECTORS = frozenset("of in for to the and on as at by with over a an vs or from per into under between".split())

# Ordinary words of explanatory writing. They carry a term only together with a
# more specific word, so they may not stand alone or sit at the edge of a phrase
# unless the author set the phrase apart as a heading, a definition or in bold.
WEAK = frozenset("""
ability able accordingly actual actually add added adding addition additional additionally address addressed adds
advantage advantages affect affected again ago ahead aim allow allowed allowing allows alternative alternatively
alternatives amount amounts answer answers appear appeared appears applicable applied applies apply applying
approach approaches appropriate area areas ask asked asking aspect aspects assume assumed assumes assuming attempt
attempts available avoid aware bad based basic basically basics basis begin beginning begins behavior believe
benefit benefits best better big bit bottom brief briefly bring brings broad build building built call called
calling calls came care case cases cause caused causes certain certainly chance change changed changes changing
chapter chapters check checked checking checks choice choices choose chosen clear clearly close closely come comes
coming common commonly compare compared complete completed completely complex concept concepts concern concerned
concerns consider considered considering consist consists contain contained containing contains content contents
continue continued continues correct correctly correspond corresponding course cover covered covers create created
creates creating current currently day days deal decide decided define defined defines definition definitions
depend depending depends describe described describes describing description desired detail detailed details
determine determined determines did difference differences different differently difficult direct directly discuss
discussed discusses discussion does doing done due earlier early easier easily easy effect effective effectively
effects effort either end ends enough ensure ensures ensuring entire entirely equal equivalent especially essential
essentially every exact exactly example examples except exercise exercises exist existing exists expect expected
explain explained explains extra fact facts fairly familiar far fast feature features feel few figure figures final
finally find finding finds fine first five fix fixed focus follow followed following follows form forms found four
frequently full fully further future gave general generally get gets getting give given gives giving go goal goals
goes going gone good got great greater group groups guide half hand handle handled happen happened happens hard
having help helpful helps high higher highly hold holds hope idea ideas ideal identify identified imagine
immediately important importantly improve include included includes including increase increased indicate indicated
indicates individual information initial initially inside instance instead intended interest interested interesting
introduce introduced introduces introduction involve involved involves issue issues item items keep keeping keeps
kept kind kinds know knowing known knows lab labs large largely larger last later latest latter lead leads learn
learned learning leave leaves left length lesson lessons level levels likely limit limited line lines little long
longer look looked looking looks lot lots low lower made main mainly major make makes making manner many matter
may mean meaning means meant mention mentioned method methods middle might minimum minute minutes moment month
months move moved moves moving multiple must name named names necessary need needed needs never new newer next nice
normal normally note noted notes nothing notice now number numbers objective objectives obtain obtained obvious
obviously occur occurred occurs offer offered offers old older one ones open opened option options order original
originally output outside overall overview page pages part particular particularly parts past people perform
performed performing performs piece pieces place placed places plain please plus point points poor possible
possibly potential potentially practice prefer preferred present presented presents pretty previous previously
primarily primary prior probably problem problems proceed produce produced produces proper properly provide
provided provides providing purpose purposes put puts question questions quick quickly quite range rate rather
reach read reader readers reading reads ready real really reason reasons recall recent recently recommend
recommended refer reference references referred refers regard regarding regardless related relatively relevant
remain remaining remains remember remove removed removes removing repeat repeated replace replaced represent
represented represents require required requires requiring respectively rest result resulting results return
returned returning returns review right run running runs said same saw say saying says second section sections see
seem seems seen select selected sense separate separately set sets setting several shall short shorter show showed
showing shown shows side significant significantly similar similarly simple simpler simplest simply single
situation situations six size slide slides slightly small smaller solution solutions solve sometimes soon sort
sorts special specific specifically specified specify stand standard start started starting starts state stated
states stay step steps still stop stopped straightforward student students study subject subsequent success
successful successfully suggest suggested suggests suitable summary support supported supports suppose sure table
tables take taken takes taking talk task tasks tell tells ten term terms text thing things think third thought
three time times tip today together took top topic topics total toward tried tries true try trying turn turned
turns two type types typical typically understand understanding unique unlike unlikely upper usage use used useful
uses using usual usually value values variety various vary version versions view want wanted wants way ways week
weeks went whole wide widely will wish word words work worked working works worth would write writes writing
written wrong year years yet zero
""".split())

# Titles that every book has; they name a part of the book, not a subject.
# Weak words that are plain nouns. Alone they say little, but they build real terms:
# "return value", "type conversion", "file name", "word frequency".
NOUNISH = frozenset("""
address area behavior bit build call case change check choice content course definition description detail effect
feature form group information instance issue item length level limit line method name number objective option
order output page point practice problem purpose question range rate reference result review section sense set
setting side size solution sort standard state step subject support table task term text time topic type usage
value version view word work zero read write run return start stop open close find select replace remove study
day week month year hand
""".split())
VAGUE = WEAK - NOUNISH  # Words that make a phrase vague when it starts or ends with them: "new list", "use case".

GENERIC_HEADINGS = frozenset("""
abstract acknowledgements acknowledgments agenda appendix bibliography conclusion conclusions contents
copyright credits disclaimer exercises foreword glossary index introduction notes objectives outline overview
preface questions recap references resources review summary synopsis
""".split()) | {"table of contents", "further reading", "about the author", "about this book", "key points",
                "learning objectives", "lab objectives", "course roadmap", "see also", "in this chapter",
                "chapter summary", "what's next", "next steps", "about the authors", "additional resources"}

# Words that label a part of a document. "Chapter 5" and "Figure 11" are not subjects.
PART_LABELS = frozenset("""
chapter section appendix figure fig table lab exercise step part module unit lesson book volume listing example
page slide day
""".split())

# Capitalised words that are not names.
NOT_NAMES = frozenset("""
january february march april june july august september october november december monday tuesday wednesday
thursday friday saturday sunday note notes warning tip caution important todo ok yes no true false none null
figure table chapter section appendix
""".split())


# First names, for telling "Alan Turing" from "Windows Server". Names that are also ordinary or technical words
# (will, mark, max, ruby, julia, rose, grant, page, jan) are left out on purpose.
GIVEN_NAMES = frozenset("""
aaron abigail adam adrian ahmed alan albert alex alexander alexandra alfred alice alicia allen amanda amy andrea
andrew andy angela anna anne anthony arthur barack barbara barry ben benjamin bernard beth betty bill bjarne blaise
bram brenda brian bruce bryan carl carlos carol caroline catherine charles charlie cheryl chris christian christina
christine christopher claude clifford colin craig dale dan daniel danielle darren dave david debbie deborah dennis
diana diane dirk dmitri dolores donald donna doris doug douglas dylan edgar edmund edsger edward edwin elizabeth
ellen emily emma eric erik ernest eugene evan frances francis frederick gary gavin geoffrey george gerald gilbert
gordon grace graham greg gregory guido hannah hans harold harry heather heinz helen henry herbert howard hugh ian
isaac jack jacob james jane janet jason jean jeff jeffrey jennifer jeremy jerry jessica jim joan joe joel john
jonathan jorg joseph joshua joyce juan judith julian julie justin jörg karen karl katherine kathleen kathryn keith
kelly ken kenneth kevin kim klaus kyle larry laura lawrence lee leonard leslie linda linus lisa lois louis lucy luis
margaret maria marie marilyn mario martha martin mary matt matthew megan melissa michael michelle mike nancy natalie
nathan neil nicholas nick nicole niklaus noam norman oliver olivia oscar patricia patrick paul peter phil philip
phillip pierre rachel ralph randy raymond rebecca richard rick rob robert roger ronald ross roy russell ruth ryan
samuel sandra sara sarah scott sean sergey shafi sharon shirley silvio simon sophie stanley stephanie stephen steve
steven susan tamara ted teresa terry theodore thomas tim timothy tom tony tyler valerie vera vernon victor vincent
vint virginia walter wayne wendy whitfield william wolfgang yann zachary
""".split())


# PowerShell approved verbs. A cmdlet is a verb, a hyphen and a noun: Invoke-AADIntReconAsOutsider.
CMDLET_VERBS = frozenset("""
Add Approve Assert Backup Block Build Checkpoint Clear Close Compare Complete Compress Confirm Connect Convert
ConvertFrom ConvertTo Copy Debug Deny Deploy Disable Disconnect Dismount Edit Enable Enter Exit Expand Export Find
Format Get Grant Group Hide Import Initialize Install Invoke Join Limit Lock Measure Merge Mount Move New Open
Optimize Out Ping Pop Protect Publish Push Read Receive Redo Register Remove Rename Repair Request Reset Resize
Resolve Restart Restore Resume Revoke Save Search Select Send Set Show Skip Split Start Step Stop Submit Suspend
Switch Sync Test Trace Unblock Undo Uninstall Unlock Unprotect Unpublish Unregister Update Use Wait Watch Write
""".split())
