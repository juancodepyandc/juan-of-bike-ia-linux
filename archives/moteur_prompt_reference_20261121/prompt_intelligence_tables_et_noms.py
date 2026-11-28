# Archivé le 21/11/2026 depuis agi_core/prompt_intelligence.py (lignes 223-495 et 650-710 au commit 640607d) : tables de traduction
# mot à mot français→anglais, dictionnaire de personnages nommés et ancienne traduction qui les appliquait.
# Retirés du moteur : « cheveux argentés » devenait « silver-white hair », « rouge » « crimson red » et la phrase
# « une escrimeuse aux longs cheveux argentés » sortait « a escrimeuse aux longs silver-white hair » (banc du
# 21/11/2026, application/output/3d/banc/20261121_suite/personnage_anime_mouvement_t0/prompt/prompt.txt) ; un
# dictionnaire de noms est une règle par sujet, interdite (AGENTS.md, règle 10). Code mort, jamais importé.
import re

# Dictionnaire sémantique FR -> EN enrichi pour traduction naturelle & précise hors-ligne / fallback
FR_TO_EN_PHRASES: list[tuple[str, str]] = [
    (r"\b(?:fais[- ]?moi|fait[- ]?moi|cree[- ]?moi|creer|genere[- ]?moi|generer|dessine[- ]?moi|je\s+veux|je\s+voudrais|peux[- ]?tu\s+faire)\b", ""),
    (r"\bavec\s+des\s+textures?\s+de\s+personne\s+r[eé]elle\b", "with photorealistic real human skin textures and natural pores"),
    (r"\btextures?\s+de\s+personne\s+r[eé]elle\b", "photorealistic real human skin textures and natural pores"),
    (r"\btextures?\s+r[eé]elles?\b", "authentic physical real-world textures"),
    (r"\bpersonne\s+r[eé]elle\b", "real living human person"),
    (r"\bpersonnage\s+r[eé]el\b", "real-life person"),
    (r"\bun\s+perso\s+d[' ]?anim[eé]\b", "an authentic anime character"),
    (r"\bun\s+personnage\s+d[' ]?anim[eé]\b", "an authentic anime character"),
    (r"\bun\s+perso\s+anim[eé]\b", "an authentic anime character"),
    (r"\bun\s+personnage\s+anim[eé]\b", "an authentic anime character"),
    (r"\bun\s+personnage\s+de\s+cartoon\b|\bun\s+perso\s+cartoon\b|\bun\s+personnage\s+cartoon\b", "an expressive 3D cartoon character"),
    (r"\bun\s+personnage\s+de\s+dessin\s+anim[eé]\b", "an expressive animated cartoon character"),
    (r"\ben\s+figurine\s+cartoon\b|\ben\s+cartoon\s+figurine\b", "transformed into a stylized 3D cartoon collectible figurine"),
    (r"\ben\s+figurine\b|\bversion\s+figurine\b|\bstyle\s+figurine\b", "as a stylized collectible 3D figurine"),
    (r"\ben\s+funko\s*pop\b|\bstyle\s+funko\s*pop\b", "as a stylized vinyl Funko Pop collectible figure with oversized head"),
    (r"\ben\s+cartoon\b|\bstyle\s+cartoon\b|\bversion\s+cartoon\b|\bfa[cç]on\s+cartoon\b", "in vibrant 3D cartoon style with expressive cartoon proportions"),
    (r"\ben\s+dessin\s+anim[eé]\b|\bstyle\s+dessin\s+anim[eé]\b|\bfa[cç]on\s+dessin\s+anim[eé]\b", "in expressive animated cartoon style"),
    (r"\ben\s+pixar\b|\bstyle\s+pixar\b|\bfa[cç]on\s+pixar\b", "in expressive Pixar/Disney 3D animated feature film style"),
    (r"\ben\s+chibi\b|\bstyle\s+chibi\b|\bversion\s+chibi\b", "in cute super-deformed chibi 3D style"),
    (r"\ben\s+peluche\b|\bstyle\s+peluche\b|\bfa[cç]on\s+peluche\b", "as a soft stitched 3D plush toy"),
    (r"\ben\s+jouet\b|\bstyle\s+jouet\b", "as a stylized 3D articulated toy figure"),
    (r"\ben\s+p[aâ]te\s+[aà]\s+modeler\b|\ben\s+clay(?:mation)?\b|\bstyle\s+clay(?:mation)?\b", "in tactile claymation stop-motion sculpted clay style"),
    (r"\ben\s+lego\b|\bstyle\s+lego\b", "as a stylized 3D LEGO minifigure"),
    (r"\ben\s+low[- ]?poly\b|\bstyle\s+low[- ]?poly\b", "in crisp faceted low-poly 3D game art style"),
    (r"\ben\s+voxel\b|\bstyle\s+voxel\b", "in cubic 3D voxel art style"),
    (r"\ben\s+(?:style\s+|version\s+)?cubique\b|\bstyle\s+cubique\b|\bversion\s+cubique\b", "in cubic 3D blocky voxel geometry style made of sharp 3D cubes"),
    (r"\ben\s+bd\b|\ben\s+bande\s+dessin[eé]e\b|\bstyle\s+bd\b", "in expressive Franco-Belgian comic book cartoon style"),
    (r"\ben\s+caricature\b|\bstyle\s+caricature\b", "in expressive stylized 3D caricature style"),
    (r"\ben\s+anim[eé]\b|\bstyle\s+anim[eé]\b", "in authentic anime style"),
    (r"\ben\s+manga\b|\bstyle\s+manga\b", "in authentic manga style"),
    (r"\bun\s+perso\b", "a character"),
    (r"\bun\s+personnage\b", "a character"),
    (r"\bune\s+personne\b", "a real person"),
    (r"\bdans\s+la\s+main\s+droite\b|\bmain\s+droite\b", "in the right hand"),
    (r"\bdans\s+la\s+main\s+gauche\b|\bmain\s+gauche\b", "in the left hand"),
    (r"\bdans\s+chaque\s+main\b", "in each hand"),
    (r"\ba\s+deux\s+mains\b", "wielded with both hands"),
    (r"\bsur\s+le\s+dos\b", "mounted on the back"),
    (r"\bsur\s+l[' ]?epaule\b", "perched on the shoulder"),
    (r"\bau\s+premier\s+plan\b", "in the foreground"),
    (r"\ben\s+arriere[- ]?plan\b", "in the background"),
    (r"\bvue\s+de\s+face\b", "front view"),
    (r"\bvue\s+de\s+dos\b", "back view"),
    (r"\bvue\s+de\s+profil\b", "side profile view"),
    (r"\bcorps\s+entier\b|\ben\s+pied\b", "full-body head-to-toe framing"),
    (r"\btorse\s+nu\b", "bare-chested with defined upper body musculature"),
    (r"\bbras\s+croises\b", "with arms crossed"),
    (r"\bqui\s+marche\b", "walking in a natural balanced stride"),
    (r"\bqui\s+court\b", "running dynamically with athletic momentum"),
    (r"\bqui\s+danse\b", "performing an expressive dance pose"),
    (r"\bqui\s+saute\b", "leaping mid-air in a dynamic jump"),
    (r"\bqui\s+vole\b", "floating and flying gracefully mid-air"),
    (r"\bqui\s+se\s+bat\b", "in a dynamic martial combat stance"),
    (r"\bqui\s+lance\s+du\s+feu\b", "casting swirling incandescent flames from their hands"),
    (r"\ben\s+feu\b", "wreathed in dynamic glowing flames"),
    (r"\bde\s+feu\b", "of fire"),
    (r"\bde\s+glace\b", "of frost and crystalline ice"),
    (r"\bde\s+foudre\b", "of crackling lightning"),
    (r"\bd[' ]?ombre\b", "of shadow"),
    (r"\bchevalier\s+noir\b", "dark armored knight"),
    (r"\bchevalier\b", "armored knight"),
    (r"\bguerrier\b", "warrior"),
    (r"\bguerriere\b", "female warrior"),
    (r"\bmage\b", "arcane mage"),
    (r"\bsorcier\b", "sorcerer"),
    (r"\bsorciere\b", "sorceress"),
    (r"\bsamourai\b", "samurai"),
    (r"\bchapeau\s+de\s+paille\b", "iconic straw hat"),
    (r"\bcheveux\s+roses?\b", "spiky salmon-pink hair"),
    (r"\bcheveux\s+blonds?\b", "golden blonde hair"),
    (r"\bcheveux\s+noirs?\b", "jet-black hair"),
    (r"\bcheveux\s+blancs?\b|\bcheveux\s+argentes?\b", "silver-white hair"),
    (r"\bcheveux\s+rouges?\b", "crimson red hair"),
    (r"\bcheveux\s+bleus?\b", "cobalt blue hair"),
    (r"\byeux\s+bleus?\b", "vivid blue eyes"),
    (r"\byeux\s+verts?\b", "emerald green eyes"),
    (r"\byeux\s+rouges?\b", "glowing crimson eyes"),
    (r"\byeux\s+dores?\b|\byeux\s+jaunes?\b", "golden-amber eyes"),
    (r"\bveste\s+noire?\b", "tailored black jacket"),
    (r"\bveste\s+rouge\b", "crimson jacket"),
    (r"\bmanteau\s+long\b", "long flowing coat"),
    (r"\barmure\s+complete\b", "full articulated plate armor"),
    (r"\barmure\b", "ornate armor"),
    (r"\bepee\b", "sword"),
    (r"\bkatana\b", "forged katana blade"),
    (r"\bbouclier\b", "shield"),
    (r"\barc\b", "bow"),
    (r"\bbaton\s+magique\b", "arcane staff"),
    (r"\bdans\s+une\s+foret\b", "in an atmospheric ancient forest"),
    (r"\bsur\s+une\s+falaise\b", "standing on a dramatic rocky cliffside"),
    (r"\bdans\s+une\s+ville\b", "in a detailed urban street environment"),
    (r"\bde\s+nuit\b", "at night under dramatic moonlight"),
    (r"\bau\s+coucher\s+du\s+soleil\b", "at golden hour sunset"),
    (r"\bportrait\s+d[' ]?un[e]?\b", "portrait of a"),
    (r"\bdans\s+son\s+atelier\b", "in his traditional workshop"),
    (r"\bsans\s+changer\s+le\s+reste\b", "without altering any other aspect of the subject or scene"),
    (r"\bmodifie\s+la\s+couleur\b", "modify the color"),
    (r"\bchange\s+la\s+couleur\b", "change the color"),
    (r"\bbleu\s+nuit\b", "midnight blue"),
    (r"\bvieil(?:le)?\b|\bvieux\b", "elderly"),
    (r"\bhorloger\b", "master watchmaker"),
    (r"\bsuisse\b", "Swiss"),
    (r"\batelier\b", "artisan workshop"),
    (r"\bchange\s+sa\b", "change their"),
    (r"\bchange\s+son\b", "change their"),
    (r"\bajoute\s+un[e]?\b", "add a"),
    (r"\benleve\s+le\b", "remove the"),
    (r"\benleve\s+la\b", "remove the"),
    (r"\bgarde\s+le\s+meme\b", "preserve the exact same"),
]

FR_STOPWORD_CLEANUP: list[tuple[str, str]] = [
    (r"\bde\s+sa\b|\bde\s+son\b", "of their"),
    (r"\bsa\b|\bson\b", "their"),
    (r"\bd[' ]?un[e]?\b", "of a"),
    (r"\bavec\b", "with"),
    (r"\bsans\b", "without"),
    (r"\bdans\b", "in"),
    (r"\bsur\b", "on"),
    (r"\bsous\b", "under"),
    (r"\bdevant\b", "in front of"),
    (r"\bderriere\b", "behind"),
    (r"\bentre\b", "between"),
    (r"\bpour\b", "for"),
    (r"\bmais\b", "but"),
    (r"\bet\b", "and"),
    (r"\bou\b", "or"),
    (r"\ben\b", "into"),
    (r"\btr[eè]s\b", "very"),
    (r"\bplus\b", "more"),
    (r"\bmoins\b", "less"),
    (r"\bgrand[e]?\b", "tall"),
    (r"\bpetit[e]?\b", "small"),
    (r"\bbeau\b|\bbelle\b", "striking"),
    (r"\bsombre\b", "dark"),
    (r"\blumineux\b|\blumineuse\b", "luminous"),
    (r"\br[eé]aliste\b", "photorealistic"),
    (r"\brouge[s]?\b", "crimson red"),
    (r"\bbleu[e]?s?\b", "deep blue"),
    (r"\bvert[e]?s?\b", "emerald green"),
    (r"\bnoir[e]?s?\b", "obsidian black"),
    (r"\bblanc(?:he)?s?\b", "pure white"),
    (r"\bdor[eé][e]?s?\b", "burnished gold"),
    (r"\bargent[eé][e]?s?\b", "polished silver"),
    (r"\bviolet(?:te)?s?\b", "royal violet"),
    (r"\bhomme\b", "man"),
    (r"\bfemme\b", "woman"),
    (r"\bgarcon\b", "young man"),
    (r"\bfille\b", "young woman"),
    (r"\bvisage\b", "face"),
    (r"\bregard\b", "gaze"),
    (r"\bsourire\b", "confident smile"),
    (r"\bmain[s]?\b", "hands"),
    (r"\bbras\b", "arms"),
    (r"\bjambes?\b", "legs"),
    (r"\bcheveux\b", "hair"),
    (r"\byeux\b", "eyes"),
    (r"\bpeau\b", "skin"),
    (r"\btenue\b|\bvetements?\b|\bhabits?\b", "outfit"),
    (r"\bveste\b", "jacket"),
    (r"\bmanteau\b", "coat"),
    (r"\bpantalon\b", "trousers"),
    (r"\bchaussures?\b", "footwear"),
    (r"\bchapeau\b", "hat"),
    (r"\blunettes?\b", "glasses"),
    (r"\bmontre\b", "mechanical watch"),
    (r"\bvoiture\b", "car"),
    (r"\bmoto\b", "motorcycle"),
    (r"\bvelo\b", "bicycle"),
    (r"\bmaison\b", "house"),
    (r"\bchateau\b", "castle"),
    (r"\bpaysage\b", "landscape"),
    (r"\bmontagne[s]?\b", "mountains"),
    (r"\bmer\b|\bocean\b", "ocean"),
    (r"\bplage\b", "coastal beach"),
    (r"\bforet\b", "forest"),
    (r"\bchat\b", "cat"),
    (r"\bchien\b", "dog"),
    (r"\bloup\b", "wolf"),
    (r"\bdragon\b", "dragon"),
    (r"\boiseau\b", "bird"),
]


# Connaissances visuelles canoniques pour les personnages/univers connus afin que même un prompt
# ultra-court ("Natsu", "Sangoku", "Luffy") soit développé avec ses vrais attributs visuels en anglais
CANONICAL_CHARACTER_LORE: dict[str, str] = {
    "natsu": "Natsu Dragneel from Fairy Tail, athletic young anime fire mage with spiky salmon-pink hair, sharp dark eyes, iconic white-and-black checkered scale scarf around his neck, open black sleeveless waistcoat with gold trim over bare muscular chest, white knee-length trousers, black open-toed sandals, red Fairy Tail guild mark on his right shoulder",
    "lucy": "Lucy Heartfilia from Fairy Tail, expressive anime celestial spirit mage with golden blonde hair tied in side tails, warm brown eyes, iconic blue-and-white fitted top, pleated skirt, leather belt with golden Celestial Spirit keys and whip",
    "goku": "Son Goku from Dragon Ball, muscular anime martial artist with iconic wild spiky jet-black hair, determined dark eyes, signature bright orange martial arts gi over a royal blue undershirt, blue wristbands, blue sash belt, and martial arts boots",
    "sangoku": "Son Goku from Dragon Ball, muscular anime martial artist with iconic wild spiky jet-black hair, determined dark eyes, signature bright orange martial arts gi over a royal blue undershirt, blue wristbands, blue sash belt, and martial arts boots",
    "kakarot": "Son Goku (Kakarot) from Dragon Ball, muscular anime martial artist with iconic wild spiky jet-black hair, determined dark eyes, signature bright orange martial arts gi over a royal blue undershirt, blue wristbands, and martial arts boots",
    "vegeta": "Vegeta from Dragon Ball, proud Saiyan prince with tall flame-shaped spiky black hair, sharp widow's peak, intense frowned gaze, royal blue bodysuit under white-and-gold Saiyan battle armor with shoulder pauldrons, white gloves and boots",
    "gohan": "Son Gohan from Dragon Ball, athletic anime martial artist with spiky black hair, determined gaze, purple or orange martial arts gi, wristbands, and fighting boots",
    "sangohan": "Son Gohan from Dragon Ball, athletic anime martial artist with spiky black hair, determined gaze, purple or orange martial arts gi, wristbands, and fighting boots",
    "trunks": "Future Trunks from Dragon Ball, anime warrior with lavender-purple hair parted in the middle, cropped blue Capsule Corp denim jacket, black undershirt, belt with sword sheath strapped across his back",
    "broly": "Broly from Dragon Ball Super, towering hyper-muscular Saiyan warrior with wild spiky black-and-green hair, scar across his chest and cheek, purple ear pelt around his waist, black leggings and green battle boots",
    "piccolo": "Piccolo from Dragon Ball, tall Namekian warrior with green skin, pointed ears, two forehead antennae, purple martial arts gi with weighted white cape and turban",
    "frieza": "Frieza from Dragon Ball, sleek white-and-purple galactic tyrant with glossy purple cranial dome, red eyes, bio-armor shoulders, and long prehensile tail",
    "freezer": "Frieza from Dragon Ball, sleek white-and-purple galactic tyrant with glossy purple cranial dome, red eyes, bio-armor shoulders, and long prehensile tail",
    "luffy": "Monkey D. Luffy from One Piece, energetic anime pirate captain wearing his signature woven straw hat with a red ribbon, tousled black hair, small scar under his left eye, open red vest, blue denim shorts, yellow sash, and sandals",
    "zoro": "Roronoa Zoro from One Piece, muscular anime swordsman with cropped green hair, three gold earrings on his left ear, scar over his left eye, dark green coat, crimson haramaki sash holding three katana swords at his waist",
    "zorro": "Roronoa Zoro from One Piece, muscular anime swordsman with cropped green hair, three gold earrings on his left ear, scar over his left eye, dark green coat, crimson haramaki sash holding three katana swords at his waist",
    "sanji": "Vinsmoke Sanji from One Piece, suave anime martial artist chef with blonde hair covering one eye, curled eyebrow, tailored black double-breasted suit, dress shirt and tie",
    "shanks": "Red-Haired Shanks from One Piece, charismatic anime pirate captain with crimson-red hair, three parallel scars across his left eye, flowing black captain cloak, white shirt and cutlass sword",
    "ace": "Portgas D. Ace from One Piece, athletic anime fire pirate with freckled face, orange cowboy hat with red beads, bare muscular torso with whitebeard tattoo on his back, black shorts and flame powers",
    "naruto": "Naruto Uzumaki from Naruto, spirited anime ninja with spiky bright yellow-blond hair, cobalt blue eyes, three whisker marks on each cheek, Konoha metal headband, orange-and-black zip-up ninja jumpsuit, and ninja sandals",
    "sasuke": "Sasuke Uchiha from Naruto, composed anime ninja with spiky black hair framing his face, dark Sharingan eyes, high-collared Uchiha outfit with rope belt and Kusanagi sword",
    "kakashi": "Kakashi Hatake from Naruto, elite anime ninja with gravity-defying silver-white spiky hair, dark face mask covering nose and mouth, slanted Konoha headband over his left Sharingan eye, green flak vest over dark blue uniform",
    "itachi": "Itachi Uchiha from Naruto, calm anime ninja with long dark hair tied in a low ponytail, facial tear-trough lines, glowing red Sharingan eyes, black Akatsuki cloak with red clouds and high collar",
    "madara": "Madara Uchiha from Naruto, legendary anime warlord with long wild spiky black hair, crimson gunbai war fan, layered crimson plate armor over dark blue tunic, Rinnegan/Sharingan eyes",
    "gojo": "Satoru Gojo from Jujutsu Kaisen, tall slender anime sorcerer with snow-white spiky hair, luminous sky-blue Six Eyes (or signature black blindfold), dark high-necked Jujutsu High uniform jacket",
    "sukuna": "Ryomen Sukuna from Jujutsu Kaisen, menacing anime King of Curses with spiky pinkish-salmon hair, symmetrical black cursed tattoo markings across face, chest and arms, extra pair of eyes beneath his main crimson eyes",
    "tanjiro": "Tanjiro Kamado from Demon Slayer, kind-hearted anime swordsman with burgundy-tipped ruffled black hair, dark red eyes, flame-like scar on his forehead, hanafuda earrings, green-and-black checkered haori coat over a dark Demon Slayer corps uniform, carrying a black Nichirin katana",
    "nezuko": "Nezuko Kamado from Demon Slayer, anime girl with long black hair fading to flame-orange at the tips, soft pink eyes, bamboo muzzle tied with a red ribbon, pink geometric-patterned kimono with red-and-white checkered obi",
    "ichigo": "Ichigo Kurosaki from Bleach, tall anime Soul Reaper with spiky bright orange hair, brown eyes, black shihakusho kimono robe with white sash and oversized Zangetsu cleaver sword",
    "saitama": "Saitama from One Punch Man, anime hero with a smooth bald head, calm deadpan expression, bright yellow one-piece superhero jumpsuit with a white zipper, flowing white cape, red gloves and red boots",
    "eren": "Eren Yeager from Attack on Titan, intense anime soldier with dark brown hair, striking green eyes, Survey Corps cropped brown leather jacket with Wings of Freedom emblem, white trousers, vertical maneuvering harness and dual blades",
    "levi": "Levi Ackerman from Attack on Titan, sharp-featured anime captain with undercut black hair, steel-grey eyes, white cravat, Survey Corps jacket, green cloak, and dual ODM gear blades",
    "livai": "Levi Ackerman from Attack on Titan, sharp-featured anime captain with undercut black hair, steel-grey eyes, white cravat, Survey Corps jacket, green cloak, and dual ODM gear blades",
    "mikasa": "Mikasa Ackerman from Attack on Titan, agile anime soldier with chin-length black hair, dark eyes, iconic crimson red scarf, Survey Corps leather jacket and ODM gear",
    "frieren": "Frieren, slender elven anime mage with long silver-white twin-tails, green eyes, pointed elf ears, white-and-gold striped capelet over a white tunic dress, carrying her red-gemmed golden mage staff",
    "guts": "Guts from Berserk, towering scarred dark-fantasy anime swordsman with cropped black hair with a white forelock, black Berserker plate armor, flowing dark cloak, prosthetic iron left forearm, wielding the massive Dragon Slayer greatsword",
    "baki": "Baki Hanma from Baki, hyper-defined muscular young anime underground fighter with tousled auburn-brown hair, intense gaze, numerous battle scars across his torso, wearing white martial arts shorts",
    "killua": "Killua Zoldyck from Hunter x Hunter, agile young anime assassin with spiky silver-white hair, sharp blue cat-like eyes, dark blue long-sleeve turtleneck under a white short-sleeve shirt, and purple shorts",
    "kirua": "Killua Zoldyck from Hunter x Hunter, agile young anime assassin with spiky silver-white hair, sharp blue cat-like eyes, dark blue long-sleeve turtleneck under a white short-sleeve shirt, and purple shorts",
    "deku": "Izuku Midoriya (Deku) from My Hero Academia, determined young anime hero with messy dark-green curly hair, freckled cheeks, dark green superhero suit with red armored boots, white gloves and iron soles",
    "asta": "Asta from Black Clover, muscular compact anime magic knight with unruly ash-blond hair, black headband with red Black Bulls insignia, green eyes, wielding a giant blackened anti-magic greatsword",
    "denji": "Denji from Chainsaw Man, wild anime devil hunter with scruffy blond hair (or Chainsaw Devil hybrid head with roaring steel chainsaw blade protruding from forehead and both arms), white shirt with black tie",
    "goldorak": "Goldorak (Grendizer), iconic giant super-robot mecha with horned black-and-red head, yellow crescent chest emblem, blue torso, white-and-red forearms with crimson screw-crusher spikes, and double Harken halberd",
    "grendizer": "Goldorak (Grendizer), iconic giant super-robot mecha with horned black-and-red head, yellow crescent chest emblem, blue torso, white-and-red forearms with crimson screw-crusher spikes, and double Harken halberd",
    "pikachu": "Pikachu from Pokemon, vibrant yellow electric mouse creature with long black-tipped ears, red cheek pouches, brown back stripes, and a lightning-bolt-shaped tail",
    "dracaufeu": "Charizard (Dracaufeu) from Pokemon, powerful orange bipedal dragon creature with cream belly, large bat-like wings with teal inner membranes, and a blazing flame burning at the tip of its long tail",
    "charizard": "Charizard from Pokemon, powerful orange bipedal dragon creature with cream belly, large bat-like wings with teal inner membranes, and a blazing flame burning at the tip of its long tail",
    "mewtwo": "Mewtwo from Pokemon, sleek bipedal psychic feline-humanoid creature with pale lavender-grey body, purple tail and abdomen, three-fingered hands with spherical tips, and glowing psychic eyes",
    "lucario": "Lucario from Pokemon, bipedal jackal-like martial arts creature with blue and black fur, cream chest fur with a central spike, hand-back spikes, and four dreadlock-like aura appendages behind its head",
    "link": "Link from The Legend of Zelda, agile Hylian hero with pointed ears, blonde hair, Champion's tunic with leather cross-straps, Hylian shield and Master Sword",
    "sonic": "Sonic the Hedgehog, iconic blue anthropomorphic hedgehog with supersonic quills, emerald-green eyes, white gloves with red cuffs, and red-and-white running shoes",
    "shadow": "Shadow the Hedgehog, black-and-crimson anthropomorphic hedgehog with swept-back quills, white chest fur, golden inhibitor rings on wrists and ankles, and air shoes",
    "2b": "YoRHa No.2 Type B (2B) from NieR:Automata, android swordswoman with short silver-white bob hair, black combat visor blindfold, gothic black high-slit dress with feather trim, thigh-high boots, and Virtuous Contract katana",
    "jinx": "Jinx from Arcane / League of Legends, slender punk gunslinger with two floor-length electric-blue braids, violet-pink eyes, cloud tattoos along her right arm and shoulder, cropped halter top and striped trousers",
    "zig": "Zig from the Xilam animated cartoon series Zig & Sharko, lanky brown anthropomorphic cartoon hyena standing upright with oversized expressive yellow-and-red eyes, big dark-brown protruding snout with black nose, ragged maroon-brown ears and neck fur, tan belly patch, and mischievous toothy cartoon grin",
    "sharko": "Sharko from the Xilam animated cartoon series Zig & Sharko, muscular anthropomorphic great white cartoon shark standing upright on two legs with broad athletic shoulders, slate-blue upper skin and dorsal fin, stark white chest and belly, expressive cartoon eyes, and wide shark grin",
    "bernie zig": "Bernie from Zig & Sharko, tiny clever orange-red cartoon hermit crab with large round glasses/eyes and a spiral conical shell",
    "oggy": "Oggy from Oggy and the Cockroaches cartoon, chubby light-blue cartoon cat with a big round red nose, wide expressive eyes, grey tummy patch, black-and-white tail, and white paws",
    "asterix": "Asterix from Asterix & Obelix Franco-Belgian cartoon, short clever Gaulish warrior with a big drooping yellow-blond mustache, winged helmet, black sleeveless vest, red trousers, and green belt with gourd and short sword",
    "obelix": "Obelix from Asterix & Obelix Franco-Belgian cartoon, giant rotund Gaulish menhir deliveryman with braided red hair and red mustache, bare muscular torso above iconic vertical blue-and-white striped trousers held by a green-and-gold belt",
    "tintin": "Tintin from The Adventures of Tintin cartoon, young reporter with his iconic ginger-blond quiff hairstyle, round face, blue sweater over a white collared shirt, brown plus-fours trousers, white socks, and brown shoes",
    "lucky luke": "Lucky Luke from Franco-Belgian cartoon, tall slender lonesome cowboy with black forelock under a white cowboy hat, red neckerchief, yellow shirt under a black vest, blue jeans, and holster",
    "bob l eponge": "SpongeBob SquarePants (Bob l'eponge), cheerful yellow rectangular cartoon sea sponge with large blue eyes, prominent buck teeth, porous yellow body, white collared shirt, red tie, brown square pants, and black shoes",
    "spongebob": "SpongeBob SquarePants, cheerful yellow rectangular cartoon sea sponge with large blue eyes, prominent buck teeth, porous yellow body, white collared shirt, red tie, brown square pants, and black shoes",
    "patrick": "Patrick Star from SpongeBob SquarePants, chubby pink cartoon starfish with thick black eyebrows, round belly, and lime-green floral swim trunks",
    "bugs bunny": "Bugs Bunny from Looney Tunes cartoon, tall slender grey-and-white anthropomorphic cartoon rabbit with long upright ears, white gloves, buck teeth, and cheerful grin",
    "daffy duck": "Daffy Duck from Looney Tunes cartoon, sleek black anthropomorphic cartoon duck with bright orange bill and webbed feet and white neck ring",
    "tom et jerry": "Tom (grey-and-white anthropomorphic cartoon house cat) and Jerry (small brown cartoon mouse with large ears) from Tom and Jerry cartoon",
    "homer": "Homer Simpson from The Simpsons cartoon, yellow-skinned cartoon father with round belly, two hairs on top of his bald head, brown beard muzzle, white polo shirt, and blue trousers",
    "bart": "Bart Simpson from The Simpsons cartoon, mischievous yellow-skinned cartoon boy with spiky flat-top hair, orange-red t-shirt, blue shorts, and blue sneakers",
    "rick": "Rick Sanchez from Rick and Morty cartoon, eccentric tall slender cartoon scientist with spiky light-blue hair, unibrow, white lab coat over a teal shirt, and brown trousers",
    "morty": "Morty Smith from Rick and Morty cartoon, anxious young cartoon boy with round head, short brown hair, yellow t-shirt, and blue jeans",
    "shrek": "Shrek, large green cartoon ogre with trumpet-shaped ears, bald round head, cream tunic under a dark-brown laced leather vest, brown trousers and boots",
    "stitch": "Stitch (Experiment 626) from Disney Lilo & Stitch, compact blue alien cartoon creature with large bat-like ears with pink insides, big black eyes, dark-blue nose, and light-blue chest patch",
    "mickey": "Mickey Mouse from Disney cartoon, iconic anthropomorphic cartoon mouse with round black ears, cheerful face, red shorts with two white buttons, large yellow shoes, and white four-fingered gloves",
    "donald": "Donald Duck from Disney cartoon, white anthropomorphic cartoon duck with yellow-orange bill and webbed feet, wearing a blue sailor shirt with yellow trim and blue sailor cap",
    "dingo": "Goofy (Dingo) from Disney cartoon, tall lanky anthropomorphic cartoon dog with long droopy black ears, buck teeth, green hat, orange turtleneck, black vest, and blue trousers",
    "goofy": "Goofy from Disney cartoon, tall lanky anthropomorphic cartoon dog with long droopy black ears, buck teeth, green hat, orange turtleneck, black vest, and blue trousers",
    "minion": "Minion from Illumination 3D cartoon, capsule-shaped yellow cartoon creature wearing silver metallic goggles over large eyes, blue denim overalls, and black gloves and boots",
    "minions": "Minion from Illumination 3D cartoon, capsule-shaped yellow cartoon creature wearing silver metallic goggles over large eyes, blue denim overalls, and black gloves and boots",
    "scooby": "Scooby-Doo, large brown Great Dane cartoon dog with black spots and a teal-blue collar with a yellow SD diamond tag",
    "rayman": "Rayman, iconic cartoon platformer hero with floating limbless hands and feet, blond hair tuft, red hood on a purple torso with a white O-ring emblem, white gloves, and yellow-and-white sneakers",
    "crash bandicoot": "Crash Bandicoot, energetic orange anthropomorphic cartoon bandicoot with wide grin, brown fingerless gloves, blue denim shorts, and red high-top sneakers",
}


def translate_french_to_english_core(raw_text: str) -> str:
    """Traduit une requête française (ou bilingue) en anglais fluide tout en injectant
    les descriptions canoniques et en convertissant les négations pour éviter toute hallucination."""
    text = (raw_text or "").strip()
    if not text:
        return ""

    constraints = extract_strict_prompt_constraints(text)
    norm = _norm(text)

    # Inject canonical lore if a known character is mentioned
    canonical_matches: list[str] = []
    seen_lore: set[str] = set()
    for key, desc in CANONICAL_CHARACTER_LORE.items():
        if re.search(rf"\b{re.escape(key)}\b", norm) and desc not in seen_lore:
            # Si une transformation (ex: Super Saiyan Blue) ou une exclusion (ex: sans haut) modifie
            # la couleur de cheveux ou la tenue de base, adapte la description canonique sans conflit
            adapted_desc = desc
            if re.search(r"\b(super\s*saiyan\s*blue|ssj\s*blue|ssb)\b", norm):
                adapted_desc = adapted_desc.replace("spiky jet-black hair", "spiky radiant cyan-blue Super Saiyan Blue hair").replace("spiky black hair", "spiky radiant cyan-blue Super Saiyan Blue hair")
            elif re.search(r"\b(ultra\s*instinct|migatte)\b", norm):
                adapted_desc = adapted_desc.replace("spiky jet-black hair", "shimmering silver-white Ultra Instinct hair").replace("spiky black hair", "shimmering silver-white Ultra Instinct hair")
            elif re.search(r"\b(super\s*saiyan|ssj)\b", norm):
                adapted_desc = adapted_desc.replace("spiky jet-black hair", "upright spiky golden-yellow Super Saiyan hair").replace("spiky black hair", "upright spiky golden-yellow Super Saiyan hair")
            elif re.search(r"\b(gear\s*5|nika)\b", norm):
                adapted_desc = adapted_desc.replace("tousled black hair", "glowing white cloud-like Awakened Gear 5 hair").replace("open red vest, blue denim shorts", "all-white Awakened Gear 5 outfit with floating white cloud sash")
            if any("bare-chested" in r for r in constraints["affirmative_replacements_en"]):
                adapted_desc = re.sub(r"signature bright orange martial arts gi over a royal blue undershirt", "bare muscular torso with orange martial arts trousers", adapted_desc)
            if any("bareheaded" in r for r in constraints["affirmative_replacements_en"]):
                adapted_desc = re.sub(r"wearing his signature woven straw hat with a red ribbon,?\s*", "bareheaded with his straw hat removed, ", adapted_desc)
            canonical_matches.append(adapted_desc)
            seen_lore.add(desc)

    working = _strip_accents(constraints["cleaned_positive_text"] or text)
    for pattern, repl in FR_TO_EN_PHRASES:
        working = re.sub(pattern, repl, working, flags=re.IGNORECASE)

    for pattern, repl in FR_STOPWORD_CLEANUP:
        working = re.sub(pattern, repl, working, flags=re.IGNORECASE)

    # Clean articles at boundaries when preceded by English words
    working = re.sub(r"\b(un|une)\b", "a", working, flags=re.IGNORECASE)
    working = re.sub(r"\b(le|la|les)\b", "the", working, flags=re.IGNORECASE)
    working = re.sub(r"\b(du|des|de la|de l')\b", "of the", working, flags=re.IGNORECASE)
    working = re.sub(r"\s+([,.;!?])", r"\1", working)
    working = re.sub(r"\s{2,}", " ", working).strip(" ,.;:-")

    extra_clauses = list(constraints["mandatory_attributes_en"])
    for rep in constraints["affirmative_replacements_en"]:
        if rep.lower() not in working.lower():
            extra_clauses.append(rep)

    if canonical_matches:
        canon_str = "; ".join(canonical_matches)
        base_out = canon_str if len(working.split()) <= 3 else f"{canon_str} — {working}"
    else:
        base_out = working or text

    if extra_clauses:
        base_out = f"{base_out}. Mandatory visual details: {'; '.join(dict.fromkeys(extra_clauses))}"
    return base_out


# Ancien gabarit « objet » de analyze_and_direct_prompt, voie 3D (lignes 2409-2423 au commit 640607d). Appliqué à
# tout sujet que les motifs ne reconnaissaient pas comme personnage (« escrimeuse » absent des motifs) : il imposait
# verre, caustiques et calligraphie gravée, et « no person, no human, no body » à un être (banc du 21/11/2026).
#             else:
#                 english_expanded = (
#                     f"Single isolated physical 3D object reference of {english_core}. Complete standalone 3D volumetric form "
#                     f"with crisp sculptural silhouette, authentic physical material optics (high-refraction optical crystal/glass "
#                     f"transmission, caustics, internal light dispersion, and sharp engraved bas-relief calligraphy if glass/crystal or engraved), "
#                     f"centered three-quarter studio view on a clean white studio background. Strictly isolated object ONLY: "
#                     f"no person, no human, no man, no woman, no hands, no body."
#                 )
#                 negative_prompt = (
#                     "person, human, man, woman, boy, girl, hands holding object, body, face, legs, feet, "
#                     "opaque plastic balloon, secondary object at feet, cluttered background, watermark"
#                 )
#                 reasoning_fr = (
#                     "Objet physique isolé détecté : génération 3D volumétrique pure de l'objet seul (zéro personne hallucinée) avec physique optique des matériaux."
#                 )
