"""Short explainers that Ask SokoRadar uses to answer "why" and "how" questions.

Each note has: words that point to it, a short answer in English, Swahili and Somali (used without AI), and a longer
English text the AI may draw on. Facts come from the app's own "Does it work?" and "About" pages.
To add a note, copy one block and change it. Keep every number true to the app.
"""
import re

NOTES = [
    {"id": "how_forecast",
     "words": ["how does", "how do you", "how is the forecast", "forecast work", "model", "predict", "inavyofanya",
               "unatabiri", "utabiri", "sidee", "saadaasha", "qaabka"],
     "en": "SokoRadar forecasts each county's food price 1 to 3 months ahead from past monthly prices since 2006, using "
           "a time series model (ARIMA). It also gives a likely range, learned from past forecast errors, so about 8 in "
           "10 real prices fall inside it.",
     "sw": "SokoRadar inatabiri bei ya chakula ya kila kaunti miezi 1 hadi 3 mbele kutoka kwa bei za kila mwezi tangu 2006, "
           "kwa kutumia modeli ya mfululizo wa muda (ARIMA). Pia inatoa kiwango kinachowezekana, kilichojifunza kutoka "
           "kwa makosa ya zamani, kwa hivyo karibu bei 8 kati ya 10 huwa ndani yake.",
     "so": "SokoRadar waxay saadaalisaa qiimaha cuntada gobol kasta 1 ilaa 3 bilood kahor, iyadoo isticmaaleysa qiimihii "
           "bil kasta tan iyo 2006 iyo qaab xisaabeed (ARIMA). Waxay sidoo kale bixisaa inta uu qiimuhu u dhexeyn karo, "
           "oo laga bartay khaladaadkii hore, markaa qiyaastii 8 ka mid ah 10 qiime waxay ku dhacaan gudaheeda.",
     "more": "Data: monthly retail and wholesale prices for 47 counties from 2006 (KAMIS, WFP), with rainfall, vegetation, "
             "fuel and exchange rate data. Forecast: ARIMA on log prices. Jump warning: a LightGBM model gives the chance "
             "of a rise above 15%. Season label: WFP's ALPS method. Forecasts are made again every month when new prices "
             "arrive."},
    {"id": "jump_warning",
     "words": ["jump warning", "warning mean", "what is a warning", "may jump", "alert mean", "tahadhari ina maana",
               "onyo", "digniin", "kor u kac"],
     "en": "A jump warning means the chance of a price rise above 15% is higher than usual. It is a risk, not a certain "
           "rise: it caught about half of sharp rises one month ahead, and about 1 in 5 warnings was followed by a rise, "
           "twice the normal rate.",
     "sw": "Tahadhari ya kupanda bei ina maana kwamba uwezekano wa bei kupanda zaidi ya asilimia 15 ni mkubwa kuliko kawaida. "
           "Ni hatari, si uhakika: ilinasa karibu nusu ya mipando mikubwa mwezi mmoja mbele, na karibu tahadhari 1 kati ya "
           "5 ilifuatwa na kupanda kwa bei.",
     "so": "Digniinta kor u kaca waxay ka dhigan tahay in fursadda qiimuhu kor ugu kaco in ka badan boqolkiiba 15 ay ka "
           "badan tahay sida caadiga ah. Waa khatar, ma aha hubaal: waxay qabatay qiyaastii kala bar kor u kacyada "
           "waaweyn hal bil kahor.",
     "more": "In the sealed 2025 to 2026 test the warning caught 51% of rises above 15% one month ahead (42% at 2, 38% at "
             "3). 22% of warnings at 1 month were followed by a rise. About half of sharp rises come with no warning, "
             "often caused by things the data cannot see such as floods, conflict or policy changes."},
    {"id": "accuracy",
     "words": ["accurate", "accuracy", "how good", "how wrong", "error", "trust", "sahihi", "kuamini", "khalad", "sax"],
     "en": "In a sealed test on 2025 to 2026, months the model never saw, the forecast was off by 10.8% on average one "
           "month ahead, 12.8% at 2 months and 13.6% at 3. Potatoes are the hardest food to forecast.",
     "sw": "Katika jaribio la 2025 hadi 2026, miezi ambayo modeli haikuwahi kuona, utabiri ulikosea kwa asilimia 10.8 kwa "
           "wastani mwezi mmoja mbele, 12.8 kwa miezi 2 na 13.6 kwa miezi 3. Viazi ndivyo vigumu zaidi kutabiri.",
     "so": "Imtixaan lagu sameeyay 2025 ilaa 2026, bilo aanu qaabku hore u arag, saadaashu waxay ku khaldantay boqolkiiba "
           "10.8 celcelis ahaan hal bil kahor, 12.8 laba bilood iyo 13.6 saddex bilood. Baradhadu waa cuntada ugu "
           "adag in la saadaaliyo.",
     "more": "Backtest 2015 to 2024: average error 9.0%, 12.3% and 14.5% at 1, 2 and 3 months. The 80% range held 78% to "
             "82% of real prices. All scores use recorded market prices only, never estimates."},
    {"id": "drivers",
     "words": ["why", "what drives", "what makes", "cause", "reason", "kwa nini", "sababu", "maxaa", "sababta",
               "maxay u", "high price", "expensive", "ghali", "qaali"],
     "en": "Food prices in Kenya are mostly driven by rain and harvests, drought, fuel and transport costs, the shilling "
           "for imported food, and inflation. Prices usually rise in the lean months before harvest and fall after it.",
     "sw": "Bei za chakula Kenya huendeshwa hasa na mvua na mavuno, ukame, gharama ya mafuta na usafiri, thamani ya "
           "shilingi kwa chakula kinachoagizwa, na mfumuko wa bei. Bei kawaida hupanda kabla ya mavuno na kushuka baada yake.",
     "so": "Qiimaha cuntada Kenya waxaa inta badan saameeya roobka iyo goosashada, abaarta, qiimaha shidaalka iyo "
           "gaadiidka, shilinka ee cuntada dibadda laga keeno, iyo sicir bararka. Qiimuhu caadi ahaan wuu kordhaa "
           "bilaha ka horreeya goosashada, wuuna dhacaa kadib.",
     "more": "In arid counties drought cuts local production and pasture, so more food is brought in from far away at a "
             "higher transport cost, while herders sell animals cheaply: maize goes up as goat prices go down. "
             "SokoRadar's ticker shows diesel, the shilling, inflation and rainfall each month."},
    {"id": "season",
     "words": ["season label", "normal for the season", "alps", "stress", "crisis", "msimu", "xilli"],
     "en": "The season label compares today's price with the usual price for this month, using WFP's ALPS method: "
           "Normal, Stress, Alert or Crisis. A high label means the price is already unusually high for the time of year.",
     "sw": "Lebo ya msimu inalinganisha bei ya leo na bei ya kawaida ya mwezi huu, kwa njia ya WFP ya ALPS: Kawaida, "
           "Shinikizo, Tahadhari au Dharura.",
     "so": "Calaamadda xilliga waxay barbardhigtaa qiimaha maanta iyo qiimaha caadiga ah ee bishan, iyadoo la "
           "isticmaalayo habka ALPS ee WFP: Caadi, Cadaadis, Digniin ama Xaalad degdeg ah.",
     "more": "WFP's ALPS label only flags a market once prices are already high. In the backtest, of 347 times a market "
             "moved into ALPS Alert, SokoRadar's jump warning had warned of 51% about 2 months before."},
    {"id": "estimate",
     "words": ["estimate", "estimated", "not recorded", "makadirio", "qiyaas"],
     "en": "A price marked as an estimate was not recorded in a market that month, so it was filled in from the county's "
           "trend or nearby markets. Forecasts from estimated prices get a lower confidence label.",
     "sw": "Bei iliyoandikwa makadirio haikurekodiwa sokoni mwezi huo, kwa hivyo ilijazwa kutoka kwa mwenendo wa kaunti au "
           "masoko ya karibu. Utabiri kutoka kwa bei za makadirio hupata kiwango cha chini cha uhakika.",
     "so": "Qiimaha lagu calaamadeeyay qiyaas lagama diiwaangelin suuqa bishaas, markaa waxaa laga buuxiyay isbeddelka "
           "gobolka ama suuqyada u dhow. Saadaasha ka timaada qiyaasta waxay helaan kalsooni hoose.",
     "more": "Only part of county prices are recorded each month (about 16 counties had a recorded price in October 2026). "
             "Where to buy and all accuracy scores use recorded prices only."},
    {"id": "confidence",
     "words": ["confidence", "uhakika", "kalsooni", "high medium low"],
     "en": "Confidence shows how far past forecasts for that food were off and whether this month's price was recorded. "
           "High: the likely range is within 15% and the price was recorded. Medium: within 25%. Low: wider, or an "
           "estimated price with a wide range.",
     "sw": "Uhakika unaonyesha jinsi utabiri wa zamani wa chakula hicho ulivyokosea na kama bei ya mwezi huu ilirekodiwa. "
           "Juu: ndani ya asilimia 15 na bei ilirekodiwa. Wastani: ndani ya 25. Chini: zaidi ya hapo.",
     "so": "Kalsoonidu waxay muujinaysaa inta saadaashii hore ee cuntadaas ku khaldantay iyo in qiimaha bishan la "
           "diiwaangeliyay. Sare: gudaha boqolkiiba 15 oo la diiwaangeliyay. Dhexdhexaad: gudaha 25. Hoose: ka badan.",
     "more": "The likely range on each card is learned from past forecast errors for each food and horizon, so its width "
             "is a measure of how forecastable the food has been."},
    {"id": "drought_index",
     "words": ["pasture index", "vci", "drought index", "how do you measure drought", "satellite", "ndvi",
               "kipimo cha malisho", "cabbirka daaqa", "dayax"],
     "en": "Drought is measured with a pasture index from satellite images of how green the land is (VCI, the same "
           "index NDMA uses). It goes from 0 to 100; below 35 is drought, compared with the same month since 2005.",
     "sw": "Ukame hupimwa kwa kipimo cha malisho kutoka kwa picha za satelaiti za jinsi ardhi ilivyo kijani (VCI, kipimo "
           "kile kile NDMA hutumia). Ni kati ya 0 na 100; chini ya 35 ni ukame.",
     "so": "Abaarta waxaa lagu cabbiraa cabbirka daaqa oo laga helo sawirrada dayax-gacmeedka ee cagaarka dhulka (VCI, "
           "isla cabbirka NDMA isticmaasho). Wuxuu u dhexeeyaa 0 ilaa 100; ka hooseeya 35 waa abaar.",
     "more": "The index is a 3 month average of the Vegetation Condition Index from WFP's NDVI data on HDX, updated "
             "weekly. Drought watch shows it for every county, with a map you can play month by month."},
    {"id": "livestock_signal",
     "words": ["sell early", "hold animals", "watch closely", "how is the signal", "signal mean", "terms of trade",
               "ishara", "calaamad"],
     "en": "The herder signal comes from the pasture index: Sell early when pasture is in drought and getting worse, "
           "Watch closely when it is under pressure, Hold animals when it is normal or better. The final decision is "
           "the herder's.",
     "sw": "Ishara ya wafugaji inatoka kwa kipimo cha malisho: Uza mapema malisho yakiwa katika ukame na yanazidi "
           "kuwa mabaya, Fuatilia kwa makini yakiwa hatarini, Shikilia mifugo yakiwa ya kawaida au bora.",
     "so": "Calaamadda xoolaleyda waxay ka timaadaa cabbirka daaqa: Iibi goor hore marka daaqu abaar ku jiro oo sii "
           "xumaanayo, Si dhow ula soco marka uu cadaadis ku jiro, Hay xoolaha marka uu caadi yahay ama ka wanaagsan.",
     "more": "Terms of trade is how many kilos of maize one goat buys (NDMA). When it falls, herders can buy less food "
             "for each animal they sell, an early sign of hardship."},
    {"id": "el_nino",
     "words": ["el nino", "la nina", "oni", "enso"],
     "en": "El Nino is a warming of the Pacific Ocean that usually brings more rain than normal to Kenya in the October "
           "to December short rains, which can help harvests but also cause floods and cut roads. SokoRadar tracks it "
           "with NOAA's ONI index.",
     "sw": "El Nino ni kupata joto kwa Bahari ya Pasifiki ambako kwa kawaida huleta mvua zaidi Kenya katika mvua fupi za "
           "Oktoba hadi Desemba, ambayo inaweza kusaidia mavuno lakini pia kuleta mafuriko na kukata barabara.",
     "so": "El Nino waa kululaanshaha Badweynta Baasifigga oo caadi ahaan keena roob ka badan Kenya xilliga deyrta "
           "Oktoobar ilaa Desembar, taas oo caawin karta goosashada laakiin keeni karta fatahaad iyo go'itaanka waddooyinka.",
     "more": "ONI above 0.5 means El Nino, below minus 0.5 La Nina. SokoRadar updates ONI weekly from NOAA."},
    {"id": "where_to_buy_sell",
     "words": ["transport cost", "how is transport", "where to buy work", "where to sell work", "5%", "usafiri",
               "gaadiidka"],
     "en": "Where to buy and Where to sell compare recorded prices in nearby counties after transport. Transport uses "
           "road distance, county fuel prices and government vehicle hire rates; a county is only suggested if the gain "
           "is at least 5% after transport.",
     "sw": "Wapi kununua na Wapi kuuza hulinganisha bei zilizorekodiwa katika kaunti za karibu baada ya usafiri. Usafiri "
           "hutumia umbali wa barabara, bei za mafuta na viwango vya serikali vya kukodi magari.",
     "so": "Meesha laga iibsado iyo meesha lagu iibiyo waxay isbarbardhigaan qiimaha la diiwaangeliyay ee gobollada u dhow "
           "kadib gaadiidka. Gaadiidku wuxuu isticmaalaa masaafada waddada, qiimaha shidaalka iyo kirada gaadiidka dowladda.",
     "more": "In the backtest, the suggested county was really cheaper a month later in 85% of 956 checkable cases, "
             "saving about 20% before transport. Full loads in bigger vehicles pay most often."},
    {"id": "data_sources",
     "words": ["data come", "source", "sources", "where do you get", "updated", "update", "chanzo", "takwimu", "xogta",
               "xigasho"],
     "en": "Prices come from the Ministry of Agriculture's KAMIS and WFP, drought and livestock from NDMA bulletins and "
           "satellite data, inflation from KNBS, the shilling from CBK, rainfall from CHIRPS and temperature from KMD "
           "stations and ERA5. Food prices update monthly; rainfall, pasture and the shilling weekly.",
     "sw": "Bei zinatoka KAMIS ya Wizara ya Kilimo na WFP, ukame na mifugo kutoka taarifa za NDMA na satelaiti, mfumuko "
           "wa bei kutoka KNBS, shilingi kutoka CBK. Bei za chakula husasishwa kila mwezi; mvua na malisho kila wiki.",
     "so": "Qiimaha waxaa laga keenaa KAMIS ee Wasaaradda Beeraha iyo WFP, abaarta iyo xoolaha warbixinnada NDMA iyo "
           "dayax-gacmeedka, sicir bararka KNBS, shilinka CBK. Qiimaha cuntada bil kasta ayaa la cusboonaysiiyaa; "
           "roobka iyo daaqa toddobaad kasta.",
     "more": "Inflation is added by hand each month after KNBS publishes. NDMA goat, cattle and rural maize prices for 23 counties come in weekly from the FEWS NET Data Warehouse."},
    {"id": "limits",
     "words": ["cannot predict", "can't predict", "limits", "limitation", "wrong", "fail", "haiwezi", "ma saadaalin karto"],
     "en": "SokoRadar cannot see sudden events such as floods cutting roads, conflict, or policy changes like duty free "
           "imports, so about half of sharp rises come without a warning. Always check the market before you decide.",
     "sw": "SokoRadar haiwezi kuona matukio ya ghafla kama mafuriko yanayokata barabara, migogoro, au mabadiliko ya sera, "
           "kwa hivyo karibu nusu ya mipando mikubwa huja bila tahadhari. Hakikisha sokoni kabla ya kuamua.",
     "so": "SokoRadar ma arki karto dhacdooyinka degdegga ah sida fatahaadda go'aysa waddooyinka, colaadda, ama "
           "isbeddelka siyaasadda, markaa qiyaastii kala bar kor u kacyada waaweyn waxay yimaadaan digniin la'aan. "
           "Suuqa hubi intaadan go'aan gaarin.",
     "more": "It is an independent project for planning, not an official government service and not trading advice."},
]
SOURCE = {"en": "Source: SokoRadar's Does it work? and About pages.",
          "sw": "Chanzo: kurasa za SokoRadar za Does it work? na About.",
          "so": "Xigasho: bogagga SokoRadar ee Does it work? iyo About."}
WHY_WORDS = ["why", "how does", "how do", "how is", "what is", "what does", "explain", "kwa nini", "vipi", "eleza",
             "maxaa", "sababta", "sidee", "waa maxay", "maxay tahay"]


def find(question, top=2):
    """The notes that best match a question, best first, with their score (number of matching words)."""
    q = " " + re.sub(r"[?!.,]", " ", question.lower()) + " "
    scored = [(sum(w in q for w in n["words"]), n) for n in NOTES]
    scored = [(s, n) for s, n in scored if s > 0]
    return [n for s, n in sorted(scored, key=lambda x: -x[0])[:top]]


def is_why(question):
    q = " " + question.lower() + " "
    return any(w in q for w in WHY_WORDS)
