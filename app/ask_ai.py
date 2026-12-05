"""Ask SokoRadar: a smart assistant that answers in Swahili, Somali or English from SokoRadar's own numbers.

Free mode (no key): keyword rules find the language, county, food, month and type of question, and the answer is a
sentence template filled with SokoRadar's numbers. Nothing is made up.
AI mode (optional, free): if GROQ_API_KEY is in Streamlit secrets, an open AI model on Groq's free plan writes the
answer from the same numbers, in English or Swahili. Somali answers stay on the templates, which are checked.
It falls back to free mode at the limits (15 per visit, 300 a day) or if the AI service fails.

Questions it answers:
  price now and forecast (next month, in 2 or 3 months, or a named month), retail or wholesale
  will a food jump, which foods may jump in a county, is the price normal for the season
  where to buy cheaper near a county (after transport), where in Kenya a food is cheapest
  should I sell my animals, livestock prices, goat to maize terms of trade, which counties are in drought
  how accurate is SokoRadar, how to get SMS alerts, what can you do
"""
import datetime as dt
import difflib
import re
from pathlib import Path

import pandas as pd
import requests
import streamlit as st

import explainers

MODEL = "openai/gpt-oss-120b"          # free on Groq; change here if Groq retires it
API_URL = "https://api.groq.com/openai/v1/chat/completions"
PER_SESSION = 15
PER_DAY = 300
ARID = ["Baringo", "Garissa", "Isiolo", "Mandera", "Marsabit", "Samburu", "Tana River", "Turkana", "Wajir"]
FOODS = ["Dry Maize", "Beans Rosecoco", "Sorghum", "Red Irish Potatoes"]

# ---------------------------------------------------------------- words people use
FOOD_WORDS = {
    "Dry Maize": ["maize", "corn", "mahindi", "unga", "galley", "gallay"],
    "Beans Rosecoco": ["beans", "bean", "maharagwe", "maharage", "digir", "rosecoco"],
    "Sorghum": ["sorghum", "mtama", "masago", "haruur"],
    "Red Irish Potatoes": ["potato", "viazi", "baradho", "waru"],
}
LIVESTOCK_WORDS = ["goat", "cattle", "cow", "camel", "livestock", "live stock", "life stock", "lif stock", "lifestock",
                   "livestok", "animal", "herd", "sheep", "arig", "xoolahay", "riyahay", "geelay",
                   "mbuzi", "ng'ombe", "ngombe", "ngamia", "mifugo", "kondoo",
                   "ri'", "riyo", "riyaha", " ari ", "ariga", "arida", "lo'da", "geela", " lo' ", "geel", "xoolo", "xoolaha"]
DROUGHT_WORDS = ["drought", "pasture", "ukame", "malisho", "kiangazi", "abaar", "daaq"]
SELL_WORDS = ["sell", " uza ", "niuze", "kuuza", "iibi", "iibiyaa", "iibiyo", "iibin", "gadi", "gado"]
JUMP_WORDS = ["jump", "spike", "shoot up", "rise", "go up", "increase", "warning", "alert",
              "panda", "tahadhari", "ongezeka", "kor u kac", "kordh", "digniin", "kici"]
SEASON_WORDS = ["season", "normal", "usual", "msimu", "kawaida", "xilli", "caadi"]
BUY_WORDS = ["where to buy", "where can i buy", "where should i buy", "buy cheaper", "cheaper", "cheapest", "cheap",
             "lowest", "nunua wapi", "ninunue wapi", "wapi", "rahisi", "nafuu", "bei ya chini",
             "xagee", "jaban", "iibsado", "iibsan"]
KENYA_WORDS = ["kenya", "country", "nchini", "nchi nzima", "dalka", "everywhere"]
WHOLESALE_WORDS = ["wholesale", "jumla", "jumlo"]
SMS_WORDS = ["sms", "text me", "alert me", "subscribe", "sign up", "ussd", "ujumbe", "jiandikisha", "fariin",
             "is diiwaangeli", "any phone", "kabambe", "feature phone"]
ACCURACY_WORDS = ["accurate", "accuracy", "trust", "reliable", "sahihi", "kuamini", "uhakika", "lagu kalsoonaan", "saxsan"]
HELP_WORDS = ["help", "what can you", "how do i use", "msaada", "unaweza", "caawin", "maxaad"]
HEAT_WORDS = [" hot ", "hottest", "heat", "temperature", " warm", "joto", "kulul", "kulayl", "kuleyl", "heerkul"]
LANG_ASK = {"so": ["somali", "soomaali", "af-soomaali"], "sw": ["swahili", "kiswahili"]}
GREET_WORDS = ["hello", "hi", "hey", "habari", "jambo", "mambo", "salaam", "salaan", "asc", "nabad"]

SO_HINTS = ["qiimaha", "waa", "maxay", "imisa", "sidee", "iyo", "xoolaha", "galley", "digir", "masago", "baradho",
            "ri'", "riyo", "geel", "abaar", "daaq", "kor u", "iibi", "suuqa", "bisha", "xagee", "jaban",
            " ma ", "gobol", "salaan", "bilood", "kulul", "kulayl", "hada", "hadda", "karaa", "ayga", "ayda", "arig", "gadi"]
SW_HINTS = ["bei", "mwezi", "ujao", "mahindi", "maharagwe", "mtama", "viazi", "mbuzi", "ngombe", "ng'ombe",
            "ngamia", "mifugo", "nini", " je ", "gani", " kwa ", "niuze", "panda", "ukame", "sasa",
            "wapi", "nunua", "rahisi", "habari", "jambo", "miezi", "kaunti", "sahihi", "ziko", "nina", "joto"]

MONTH_WORDS = {
    1: ["january", "januari", "jannaayo"], 2: ["february", "februari", "febraayo"], 3: ["march", "machi", "maarso"],
    4: ["april", "aprili", "abriil"], 5: ["may", "mei", "maajo"], 6: ["june", "juni", "juun"],
    7: ["july", "julai", "luulyo"], 8: ["august", "agosti", "agoosto"], 9: ["september", "septemba", "sebtembar"],
    10: ["october", "oktoba", "oktoobar"], 11: ["november", "novemba", "nofembar"], 12: ["december", "desemba", "desembar"],
}
HORIZON_WORDS = {3: ["3 months", "three months", "miezi mitatu", "miezi 3", "saddex bilood", "3 bilood"],
                 2: ["2 months", "two months", "miezi miwili", "miezi 2", "laba bilood", "2 bilood"]}

EXAMPLES = [
    "Bei ya mahindi Kitui mwezi ujao?",
    "Should I sell my goats in Wajir now?",
    "Qiimaha galleyda Garissa ma kor u kacayaa?",
    "Where can I buy beans cheaper near Nairobi?",
    "Ni wapi mahindi ni rahisi zaidi Kenya?",
    "Which counties are in drought?",
]

# ---------------------------------------------------------------- sentences in three languages
FOOD_NAME = {
    "en": {"Dry Maize": "Dry maize", "Beans Rosecoco": "Beans (rosecoco)", "Sorghum": "Sorghum", "Red Irish Potatoes": "Red Irish potatoes"},
    "sw": {"Dry Maize": "Mahindi", "Beans Rosecoco": "Maharagwe", "Sorghum": "Mtama", "Red Irish Potatoes": "Viazi"},
    "so": {"Dry Maize": "Galley", "Beans Rosecoco": "Digir", "Sorghum": "Masago", "Red Irish Potatoes": "Baradho"},
}
PRICE_TYPE = {"en": {"Retail": "retail", "Wholesale": "wholesale"},
              "sw": {"Retail": "rejareja", "Wholesale": "jumla"},
              "so": {"Retail": "tafaariiq", "Wholesale": "jumlo"}}
MONTHS = {"en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
          "sw": ["Jan", "Feb", "Machi", "Apr", "Mei", "Juni", "Julai", "Ago", "Sep", "Okt", "Nov", "Des"],
          "so": ["Jan", "Feb", "Maarso", "Abriil", "Maajo", "Juun", "Luulyo", "Agoosto", "Sebt", "Okt", "Nof", "Dis"]}

T = {
    "en": {
        "price": "{food} in {county} ({ptype}): KES {now} per kg now ({m0}). SokoRadar expects about KES {f} in {m1}, likely between {lo} and {hi}.",
        "price_nofc": "{food} in {county} ({ptype}): KES {now} per kg now ({m0}).",
        "est": " (estimate)",
        "conf": " Confidence: {c}.",
        "jump": " Warning: it may jump 15% or more.",
        "no_jump_food": " No jump warning for it.",
        "season": " This price is {msg}.",
        "src_food": "Source: SokoRadar forecast from KAMIS market prices.",
        "jumps": "In {county}, these may jump 15% or more by {m1}: {list}.",
        "no_jumps": "No food in {county} has a jump warning for {m1}.",
        "buy": "Buy {food} in {best}: KES {pb} per kg there, KES {pl} in {county} ({m0}). Transport by a 5 to 7 tonne truck "
               "is about KES {tr} per kg, so on a full load of 5,000 kg you save about KES {save}.",
        "stay": "Buy {food} in {county}. The cheapest nearby is {near} at KES {pn} per kg against KES {pl} in {county}, "
                "but after transport it does not save at least 5%.",
        "buy_none": "SokoRadar can't compare {food} for {county} this month, because a recorded price is missing there or nearby.",
        "here_cheaper": "{county} is already the cheapest nearby for {food}: KES {pl} per kg ({m0}). Next cheapest is {near} at KES {pn}.",
        "src_buy": "Source: KAMIS recorded prices, road distances and government vehicle hire rates.",
        "cheapest": "Cheapest {food} ({ptype}) in Kenya, {m0}: {list}. Most expensive: {top}.",
        "drought_list": "Counties in drought now ({m}, pasture index below 35): {list}.",
        "no_drought": "No arid county is in drought now ({m}). Lowest pasture index: {list}.",
        "signal": "{county} ({m}): {signal}. {why} Pasture index {v}/100 (drought is below 35), last month {p}.",
        "lv": " NDMA prices ({m}): goat KES {goat}{more}.",
        "tot": " A goat buys about {kg} kg of maize.",
        "decide": " The final decision is yours.",
        "src_lv": "Source: NDMA drought bulletins and satellite pasture data.",
        "not_arid": "SokoRadar has drought and livestock data for the arid counties only: {list}.",
        "accuracy": "SokoRadar's food forecasts were off by about 11% on average one month ahead, a bit more at 2 and 3 months. "
                    "The jump warning catches about half of sharp rises. Always check the market before you decide.",
        "sms": "To use SokoRadar on any phone or get SMS alerts, open \"On any phone\" in the menu. It shows the USSD menu "
               "and how to sign up. Herders in the arid counties can also get a monthly drought SMS in Somali, Swahili or English.",
        "help": "I answer from SokoRadar's numbers. Try: \"Maize price in Kitui next month?\", \"Will beans jump in Nakuru?\", "
                "\"Where can I buy maize cheaper near Kitui?\", \"Where is sorghum cheapest in Kenya?\", "
                "\"Should I sell my goats in Wajir?\", \"Where can I sell my maize for more near Kitui?\", "
                "\"Why are prices high in Turkana?\", \"Which counties are in drought?\", \"Which county is hottest?\", "
                "\"How accurate is SokoRadar?\"",
        "heat_top": "Hottest counties in {m} (average daytime high): {list}. {waves}",
        "heat_waves": "Heat wave (2°C or more above normal): {list}.",
        "no_waves": "No county was 2°C or more above its normal.",
        "heat_county": "{county} in {m}: average daytime high {t}°C, {a} compared with its normal for that month ({label}). Days at 35°C or more: {h}.",
        "heat_none": "SokoRadar has no temperature data for {county} yet.",
        "src_heat": "Source: Kenya Meteorological Department stations via NOAA, and ERA5 estimates from Open-Meteo.",
        "sell": "Sell {food} in {best}: KES {pb} per kg there, KES {pl} in {county} ({m0}). Transport by a 5 to 7 tonne truck is about KES {tr} per kg, so on a full load of 5,000 kg you earn about KES {gain} more.",
        "sell_here": "{county} already pays the most nearby for {food}: KES {pl} per kg ({m0}).",
        "sell_stay": "Sell {food} in {county}. {near} pays KES {pn} per kg against KES {pl} here, but after transport it is not at least 5% more.",
        "greet": "Hello! ",
        "none": "SokoRadar has no numbers for that. Ask about maize, beans, sorghum or potato prices in any county, "
                "where to buy cheaper, or goats and drought in the arid counties.",
    },
    "sw": {
        "price": "{food} {county} ({ptype}): KES {now} kwa kilo sasa ({m0}). SokoRadar inatarajia karibu KES {f} mwezi {m1}, kati ya {lo} na {hi}.",
        "price_nofc": "{food} {county} ({ptype}): KES {now} kwa kilo sasa ({m0}).",
        "est": " (makadirio)",
        "conf": " Uhakika: {c}.",
        "jump": " Tahadhari: bei inaweza kupanda kwa asilimia 15 au zaidi.",
        "no_jump_food": " Hakuna tahadhari ya kupanda bei.",
        "season": " Bei hii ni {msg}.",
        "src_food": "Chanzo: utabiri wa SokoRadar, bei za soko za KAMIS.",
        "jumps": "Katika {county}, bei hizi zinaweza kupanda kwa asilimia 15 au zaidi kufikia {m1}: {list}.",
        "no_jumps": "Hakuna chakula {county} chenye tahadhari ya kupanda bei kwa {m1}.",
        "buy": "Nunua {food} {best}: KES {pb} kwa kilo huko, KES {pl} {county} ({m0}). Usafiri kwa lori la tani 5 hadi 7 ni "
               "karibu KES {tr} kwa kilo, kwa hivyo kwa mzigo kamili wa kilo 5,000 unaokoa karibu KES {save}.",
        "stay": "Nunua {food} hapo hapo {county}. Iliyo rahisi karibu ni {near} kwa KES {pn} kwa kilo dhidi ya KES {pl} {county}, "
                "lakini baada ya usafiri haiokoi angalau asilimia 5.",
        "buy_none": "SokoRadar haiwezi kulinganisha {food} kwa {county} mwezi huu, kwa sababu bei iliyorekodiwa haipo huko au karibu.",
        "here_cheaper": "{county} tayari ndiyo rahisi zaidi karibu kwa {food}: KES {pl} kwa kilo ({m0}). Inayofuata ni {near} kwa KES {pn}.",
        "src_buy": "Chanzo: bei za KAMIS, umbali wa barabara na viwango vya serikali vya kukodi magari.",
        "cheapest": "{food} ({ptype}) rahisi zaidi Kenya, {m0}: {list}. Ghali zaidi: {top}.",
        "drought_list": "Kaunti zilizo katika ukame sasa ({m}, kipimo cha malisho chini ya 35): {list}.",
        "no_drought": "Hakuna kaunti kame iliyo katika ukame sasa ({m}). Kipimo cha chini kabisa: {list}.",
        "signal": "{county} ({m}): {signal}. {why} Kipimo cha malisho ni {v}/100 (ukame ni chini ya 35), mwezi uliopita {p}.",
        "lv": " Bei za NDMA ({m}): mbuzi KES {goat}{more}.",
        "tot": " Mbuzi mmoja ananunua karibu kilo {kg} za mahindi.",
        "decide": " Uamuzi ni wako.",
        "src_lv": "Chanzo: taarifa za ukame za NDMA na data ya satelaiti.",
        "not_arid": "SokoRadar ina data ya ukame na mifugo kwa kaunti kame pekee: {list}.",
        "accuracy": "Utabiri wa bei wa SokoRadar ulikosea kwa karibu asilimia 11 kwa wastani mwezi mmoja mbele, zaidi kidogo kwa miezi 2 na 3. "
                    "Tahadhari ya kupanda bei hunasa karibu nusu ya mipando mikubwa. Hakikisha sokoni kabla ya kuamua.",
        "sms": "Kutumia SokoRadar kwenye simu yoyote au kupata tahadhari kwa SMS, fungua \"On any phone\" kwenye menyu. "
               "Inaonyesha menyu ya USSD na jinsi ya kujiandikisha. Wafugaji wa kaunti kame wanaweza pia kupata SMS ya ukame kila mwezi.",
        "help": "Ninajibu kutoka kwa takwimu za SokoRadar. Jaribu: \"Bei ya mahindi Kitui mwezi ujao?\", \"Maharagwe yatapanda Nakuru?\", "
                "\"Ninunue mahindi wapi karibu na Kitui?\", \"Wapi mtama ni rahisi zaidi Kenya?\", \"Niuze mbuzi Wajir?\", "
                "\"Kaunti gani ziko katika ukame?\"",
        "heat_top": "Kaunti zenye joto zaidi {m} (wastani wa joto la mchana): {list}. {waves}",
        "heat_waves": "Wimbi la joto (nyuzi 2 au zaidi juu ya kawaida): {list}.",
        "no_waves": "Hakuna kaunti iliyokuwa nyuzi 2 au zaidi juu ya kawaida yake.",
        "heat_county": "{county} {m}: wastani wa joto la mchana {t}°C, {a} ukilinganisha na kawaida ya mwezi huo ({label}). Siku za 35°C au zaidi: {h}.",
        "heat_none": "SokoRadar bado haina data ya joto kwa {county}.",
        "src_heat": "Chanzo: vituo vya Idara ya Hali ya Hewa Kenya kupitia NOAA, na makadirio ya ERA5 kutoka Open-Meteo.",
        "sell": "Uza {food} {best}: KES {pb} kwa kilo huko, KES {pl} {county} ({m0}). Usafiri kwa lori la tani 5 hadi 7 ni karibu KES {tr} kwa kilo, kwa hivyo kwa mzigo kamili wa kilo 5,000 unapata karibu KES {gain} zaidi.",
        "sell_here": "{county} tayari inalipa bei ya juu zaidi karibu kwa {food}: KES {pl} kwa kilo ({m0}).",
        "sell_stay": "Uza {food} hapo hapo {county}. {near} inalipa KES {pn} kwa kilo dhidi ya KES {pl} hapa, lakini baada ya usafiri si zaidi ya asilimia 5.",
        "greet": "Habari! ",
        "none": "SokoRadar haina takwimu hizo. Uliza kuhusu bei ya mahindi, maharagwe, mtama au viazi katika kaunti yoyote, "
                "wapi kununua kwa bei nafuu, au mbuzi na ukame katika kaunti kame.",
    },
    "so": {
        "price": "{food} {county} ({ptype}): KES {now} kiiloodii hadda ({m0}). SokoRadar waxay filaysaa qiyaastii KES {f} bisha {m1}, inta u dhaxaysa {lo} iyo {hi}.",
        "price_nofc": "{food} {county} ({ptype}): KES {now} kiiloodii hadda ({m0}).",
        "est": " (qiyaas)",
        "conf": " Kalsoonida: {c}.",
        "jump": " Digniin: qiimuhu wuu kor u kici karaa boqolkiiba 15 ama ka badan.",
        "no_jump_food": " Ma jirto digniin kor u kac ah.",
        "season": " Qiimahan waa {msg}.",
        "src_food": "Xigasho: saadaasha SokoRadar, qiimaha suuqa KAMIS.",
        "jumps": "{county}, qiimaha kuwan wuu kor u kici karaa boqolkiiba 15 ama ka badan ilaa {m1}: {list}.",
        "no_jumps": "{county} ma jirto cunto digniin kor u kac ah leh ilaa {m1}.",
        "buy": "{food} ka iibso {best}: KES {pb} kiiloodii halkaas, KES {pl} {county} ({m0}). Gaadiidka baabuur 5 ilaa 7 tan ah waa "
               "qiyaastii KES {tr} kiiloodii, markaa rar buuxa oo 5,000 kiilo ah waxaad ku badbaadinaysaa qiyaastii KES {save}.",
        "stay": "{food} ka iibso {county} gudaheeda. Midda ugu jaban ee u dhow waa {near} oo ah KES {pn} kiiloodii, {county} waa KES {pl}, "
                "laakiin gaadiidka kadib ma badbaadinayso ugu yaraan boqolkiiba 5.",
        "buy_none": "SokoRadar ma isbarbardhigi karto {food} {county} bishan, sababtoo ah qiime la diiwaangeliyey halkaas ama agagaarka ma jiro.",
        "here_cheaper": "{county} ayaa hadda ugu jaban agagaarka {food}: KES {pl} kiiloodii ({m0}). Midda xigta waa {near} oo ah KES {pn}.",
        "src_buy": "Xigasho: qiimaha KAMIS, masaafada waddooyinka iyo qiimaha kirada gaadiidka dowladda.",
        "cheapest": "{food} ({ptype}) ugu jaban Kenya, {m0}: {list}. Ugu qaalisan: {top}.",
        "drought_list": "Gobollada hadda abaarta ku jira ({m}, cabbirka daaqa ka hooseeya 35): {list}.",
        "no_drought": "Ma jiro gobol qallalan oo hadda abaar ku jira ({m}). Cabbirka ugu hooseeya: {list}.",
        "signal": "{county} ({m}): {signal}. {why} Cabbirka daaqa waa {v}/100 (abaartu waa ka hooseysa 35), bishii hore {p}.",
        "lv": " Qiimaha NDMA ({m}): Ariga KES {goat}{more}.",
        "tot": " Hal neef oo ariga ah waxa lagu iibsadaa qiyaastii {kg} kiilo oo galley ah.",
        "decide": " Go'aanka adigaa iska leh.",
        "src_lv": "Xigasho: warbixinta abaarta NDMA iyo xogta dayax-gacmeedka.",
        "not_arid": "SokoRadar waxay xog abaar iyo xoolo u haysaa gobollada qallalan oo keliya: {list}.",
        "accuracy": "Saadaasha qiimaha SokoRadar waxay ku khaldantay qiyaastii boqolkiiba 11 celcelis ahaan hal bil kahor, wax yar oo ka badan 2 iyo 3 bilood. "
                    "Digniinta kor u kaca waxay qabataa qiyaastii kala bar kor u kacyada waaweyn. Suuqa hubi intaadan go'aan gaarin.",
        "sms": "Si aad SokoRadar ugu isticmaasho taleefan kasta ama fariin SMS u hesho, fur \"On any phone\" liiska. Waxay muujinaysaa "
               "liiska USSD iyo sida loo is diiwaangeliyo. Xoolaleyda gobollada qallalan waxay sidoo kale heli karaan fariin abaareed bil kasta.",
        "help": "Waxaan ka jawaabaa xogta SokoRadar. Isku day: \"Qiimaha galleyda Garissa bisha soo socota?\", \"Digirta ma kor u kici doontaa Nakuru?\", "
                "\"Xagee galley jaban laga iibsadaa Kitui agagaarkeeda?\", \"Ariga Wajir ma iibiyaa?\", \"Gobollada abaartu ku jirto?\"",
        "heat_top": "Gobollada ugu kulul {m} (celceliska kulaylka maalinta): {list}. {waves}",
        "heat_waves": "Mowjad kulayl (2°C ama ka badan caadiga): {list}.",
        "no_waves": "Ma jirin gobol 2°C ama ka badan caadigiisa.",
        "heat_county": "{county} {m}: celceliska kulaylka maalinta {t}°C, {a} marka loo eego caadiga bishaas ({label}). Maalmaha 35°C ama ka badan: {h}.",
        "heat_none": "SokoRadar weli xog kulayl uma hayso {county}.",
        "src_heat": "Xigasho: saldhigyada Waaxda Saadaasha Hawada Kenya ee NOAA, iyo qiyaasaha ERA5 ee Open-Meteo.",
        "sell": "{food} ka iibi {best}: KES {pb} kiiladii halkaas, KES {pl} {county} ({m0}). Gaadiidka baabuur 5 ilaa 7 tan ah waa qiyaastii KES {tr} kiiladii, markaa rar buuxa oo 5,000 kiilo ah waxaad helaysaa qiyaastii KES {gain} oo dheeraad ah.",
        "sell_here": "{county} ayaa hadda bixisa qiimaha ugu sarreeya agagaarka {food}: KES {pl} kiiladii ({m0}).",
        "sell_stay": "{food} ku iibi {county} gudaheeda. {near} waxay bixisaa KES {pn} kiiladii, halkan waa KES {pl}, laakiin gaadiidka kadib kama badna boqolkiiba 5.",
        "greet": "Salaan! ",
        "none": "SokoRadar xogtaas ma hayso. Weydii qiimaha galleyda, digirta, masagada ama baradhada gobol kasta, "
                "meesha laga iibsado si jaban, ama riyaha iyo abaarta gobollada qallalan.",
    },
}
SEASON = {"Normal": {"en": "normal for this time of year", "sw": "ya kawaida kwa wakati huu wa mwaka", "so": "caadi xilligan sanadka"},
          "Stress": {"en": "above normal for this time of year", "sw": "juu ya kawaida kwa wakati huu wa mwaka", "so": "ka sarreeya caadiga xilligan"},
          "Alert": {"en": "unusually high for this time of year", "sw": "juu isivyo kawaida kwa wakati huu wa mwaka", "so": "si aan caadi ahayn u sarreeya xilligan"},
          "Crisis": {"en": "very high for this time of year", "sw": "juu sana kwa wakati huu wa mwaka", "so": "aad ugu sarreeya xilligan"}}
HEAT_LABEL = {"en": ["Heat wave", "Hotter than normal", "Normal", "Cooler than normal"],
              "sw": ["Wimbi la joto", "Joto kuliko kawaida", "Kawaida", "Baridi kuliko kawaida"],
              "so": ["Mowjad kulayl", "Ka kulul caadiga", "Caadi", "Ka qabow caadiga"]}
LV_GOAT = {"en": "goat", "sw": "mbuzi", "so": "Ariga"}
LV_INTRO = {"en": "Livestock signals for the arid counties ({m}): ",
            "sw": "Ishara za mifugo kwa kaunti kame ({m}): ",
            "so": "Calaamadaha xoolaha gobollada qallalan ({m}): "}
SIGNAL = {"Sell early": {"en": "Sell early", "sw": "Uza mapema", "so": "Iibi goor hore"},
          "Watch closely": {"en": "Watch closely", "sw": "Fuatilia kwa makini", "so": "Si dhow ula soco"},
          "Hold animals": {"en": "Hold animals", "sw": "Shikilia mifugo", "so": "Hay xoolaha"}}
WHY = {"Sell early": {"en": "Pasture is in drought and getting worse, so selling weaker animals now protects income.",
                      "sw": "Malisho yako katika ukame na hali inazidi kuwa mbaya, kwa hivyo kuuza mifugo dhaifu sasa kunalinda mapato.",
                      "so": "Daaqu abaar buu ku jiraa wuuna sii xumaanayaa, sidaas darteed iibinta xoolaha liita hadda waxay ilaalisaa dakhliga."},
       "Watch closely": {"en": "Pasture is under pressure, so plan which animals to sell if it gets worse.",
                         "sw": "Malisho yako hatarini, kwa hivyo panga mifugo utakayouza hali ikizidi kuwa mbaya.",
                         "so": "Daaqu wuu yaraanayaa, ee qorshee xoolaha aad iibin lahayd haddii xaaladdu xumaato."},
       "Hold animals": {"en": "Pasture is normal or better, so there is no need to sell early.",
                        "sw": "Malisho ni mazuri, kwa hivyo hakuna haja ya kuuza mapema.",
                        "so": "Daaqu waa fiican yahay, looma baahna in hore wax loo iibiyo."}}

# ---------------------------------------------------------------- Somali text reviewed by Siraji (December 2026)
T['so']['price'] = '{food} {county} ({ptype}): KES {now} kiiladii hadda ({m0}). SokoRadar waxay filaysaa qiyaastii KES {f} bisha {m1}, inta u dhaxaysa {lo} iyo {hi}.'
T['so']['stay'] = '{food} ka iibso {county} gudaheeda. Midda ugu jaban ee u dhow waa {near} oo ah KES {pn} kiiloodii, {county} waa KES {pl}, laakiin qiimaha gaadiidka kadib ma savegarayso ugu yaraan boqolkiiba 5.'
T['so']['no_drought'] = 'Ma jiro gobol qalayl ah oo hadda abaar ku jira ({m}). Cabbirka ugu hooseeya: {list}.'
T['so']['signal'] = '{county} ({m}): {signal}. {why} Cabbirka daaqa waa {v}/100 (abaartu waa ka hooseysa 35), bishii lasoodhafey {p}.'
T['so']['tot'] = ' Halka neef oo ariga ah waxa lagu iibsadaa qiyaastii {kg} kiilo oo galley ah.'
T['so']['decide'] = " Go'aanka adigaa iska leh."
T['so']['not_arid'] = 'SokoRadar waxay xog abaar iyo xoolo u haysaa gobollada qallalan oo keliya ah: {list}.'
T['so']['accuracy'] = "Saadaasha qiimaha SokoRadar waxay ku khaldantay qiyaastii boqolkiiba 11 celcelis ahaan hal bil kahor, wax yar oo ka badan 2 iyo 3 bilood. Digniinta kor u kaca waxay qaban karta qiyaastii kala bar kor u kacyada xawli ah. Suuqa hubi intaadan go'aan gaarin, macmiil."
T['so']['sms'] = 'Si aad SokoRadar ugu isticmaasho taleefan kasta ama fariin SMS u hesho, fur "On any phone" liiska. Waxay muujinaysaa liiska USSD iyo sida loo is diiwaangeliyo. Xoolaleyda gobollada qallalan ama abaarta saidka ah waxay sidoo kale heli karaan fariin abaareed bil kasta.'
T['so']['none'] = 'SokoRadar xogtaas ma hayso. Weydii qiimaha galleyda, digirta, masagada ama baradhada gobol kasta, meesha laga iibsado si jaban, ama Ariga iyo abaarta gobollada qallalan.'
SIGNAL['Watch closely']['so'] = 'Si dhow ula soco oo isha ku hay'
SIGNAL['Hold animals']['so'] = 'Hay xoolaha oo ha iska iibin hada waqti xaadirkan'
WHY['Sell early']['so'] = 'Daaqu waa abaar wuuna sii xumaanayaa, sidaas darteed iibinta xoolaha liita ama Caatada ah hadda waxay ilaalisaa dakhliga.'
WHY['Watch closely']['so'] = 'Daaqu wuu yaraanayaa, ee qorshee xoolaha aad iibin lahayd haddii xaaladdu xumaato. Hadhoow.'
WHY['Hold animals']['so'] = 'Daaqu waa fiican yahay, looma baahna in hore wax xoolaha loo iibiyo hada.'
HEAT_LABEL['so'][1] = 'Ka kulul sida caadiga ah'
HEAT_LABEL['so'][3] = 'Ka qabow sida caadiga'
T['so'] = {k: v.replace('kiiloodii', 'kiiladii') for k, v in T['so'].items()}   # kiiladii everywhere


SYSTEM = """You are Ask SokoRadar, a helper for Kenyan farmers, traders and county officers.
SokoRadar covers food price forecasts for all 47 counties, where to buy cheaper, livestock prices and sell or hold
signals for the arid counties, drought and pasture, and temperature.
Use ONLY the numbers in the FACTS you are given. Never invent prices, dates or forecasts.
If the question does not name a food, give the prices for every food in the FACTS for that county.
If the FACTS truly do not cover the question, say SokoRadar does not have that yet and suggest what it can answer.
Never mention the words "facts" or "data sheet" to the user.
Write in the language you are told to use. SokoRadar also answers in Somali and Swahili when the user writes in them. Keep it short: at most 5 sentences, plain words, no tables, no headings.
For a yes or no question like whether to sell or buy, give the signal and the main reason,
and remind the user that the final decision is theirs.
If a forecast has a confidence level, mention it.
End with the source line from the FACTS, copied exactly, on its own line."""


# ---------------------------------------------------------------- reading the question
def _has(q, words):
    return any(w in q for w in words)


EN_HINTS = [" i ", " the ", " what ", " how ", " want ", " is ", " are ", " my ", " we ", " can ", " should ",
            " which ", " where ", " price", " know ", " more ", " me ", " in ", " of ", " please "]


def detect_lang(question):
    q = " " + re.sub(r"[?!.,]", " ", question.lower()) + " "
    so = sum(h in q for h in SO_HINTS)
    sw = sum(h in q for h in SW_HINTS)
    en = sum(h in q for h in EN_HINTS)
    if en > so and en > sw:
        return "en"
    if so > sw:
        return "so"
    if sw > 0:
        return "sw"
    return "en"


def find_counties(question, counties):
    """Counties named in the question, also with small spelling mistakes (Garisa, Kakamenga)."""
    q = question.lower()
    hits = [c for c in counties if re.search(r"\b" + re.escape(c.lower()) + r"\b", q)]
    if not hits:
        lower = {c.lower(): c for c in counties}
        for word in re.findall(r"[a-z']{4,}", q):
            m = difflib.get_close_matches(word, lower.keys(), n=1, cutoff=0.82)
            if m and lower[m[0]] not in hits:
                hits.append(lower[m[0]])
    return hits[:3]


def find_foods(question):
    q = question.lower()
    return [f for f, words in FOOD_WORDS.items() if _has(q, words)]


def find_horizon(question, result):
    q = question.lower()
    for h, words in HORIZON_WORDS.items():
        if _has(q, words):
            return h
    for month, words in MONTH_WORDS.items():
        if any(re.search(r"\b" + w + r"\b", q) for w in words):
            for h in (1, 2, 3):
                t = result.loc[result["horizon"] == h, "target_month"]
                if len(t) and pd.Timestamp(t.iloc[0]).month == month:
                    return h
    return 1


def _month(ts, lang):
    ts = pd.Timestamp(ts)
    return f"{MONTHS[lang][ts.month - 1]} {ts.year}"


def _kes(v):
    return f"{v:,.0f}"


# ---------------------------------------------------------------- data (loaded once, then kept in memory)
@st.cache_resource(show_spinner=False)
def _transport():
    import transport
    return transport, transport.load_inputs()


def _vci(raw):
    import pastoral
    return pastoral, pastoral.load_vci(raw)


@st.cache_data(show_spinner=False)
def _livestock(raw):
    p = Path(raw) / "ndma_livestock.csv"
    return pd.read_csv(p) if p.exists() else pd.DataFrame()


@st.cache_data(show_spinner=False)
def _heat(raw):
    """Monthly daytime highs and how far each is from the county's normal for that month (2005 to 2024)."""
    f = Path(raw) / "county_temperature_stations.csv"
    if not f.exists():
        return pd.DataFrame()
    t = pd.read_csv(f)
    t["cm"] = t["month"].str[5:7]
    base = t[t["month"] <= "2024-12"].groupby(["county", "cm"])["tmax_c"].agg(normal="mean", years="count")
    t = t.join(base, on=["county", "cm"])
    t = t[t["years"] >= 5]
    return t.assign(anom=(t["tmax_c"] - t["normal"]).round(1))


def _heat_label(a, lang):
    return HEAT_LABEL[lang][0 if a >= 2 else 1 if a >= 1 else 2 if a > -1 else 3]


def ans_heat(raw, named, lang):
    t = T[lang]
    h = _heat(raw)
    if h.empty:
        return t["none"]
    if named:
        c = h[h["county"] == named[0]]
        if c.empty:
            return t["heat_none"].format(county=named[0])
        r = c.sort_values("month").iloc[-1]
        s = t["heat_county"].format(county=named[0], m=_month(r["month"] + "-01", lang), t=f"{r['tmax_c']:.1f}",
                                    a=f"{r['anom']:+.1f}°C", label=_heat_label(r["anom"], lang),
                                    h=int(r["hot_days_35c"]))
    else:
        m = h["month"].max()
        last = h[h["month"] == m].sort_values("tmax_c", ascending=False)
        top = ", ".join(f"{r.county} {r.tmax_c:.1f}°C" for r in last.head(3).itertuples())
        waves = last[last["anom"] >= 2].sort_values("anom", ascending=False)
        w = (t["heat_waves"].format(list=", ".join(f"{r.county} {r.anom:+.1f}°C" for r in waves.itertuples()))
             if len(waves) else t["no_waves"])
        s = t["heat_top"].format(m=_month(m + "-01", lang), list=top, waves=w)
    return s + "\n\n" + t["src_heat"]


def _row(result, county, food, ptype, h):
    g = result[(result["county"] == county) & (result["commodity"] == food) & (result["horizon"] == h)]
    if g.empty:
        return None
    x = g[g["price_type"] == ptype]
    return (x if not x.empty else g).iloc[0]


# ---------------------------------------------------------------- answers
def ans_price(result, county, foods, ptype, h, lang, season_only=False):
    t = T[lang]
    out = []
    for food in foods:
        r = _row(result, county, food, ptype, h)
        if r is None:
            continue
        now = _kes(r["origin_price_kes"]) + ("" if bool(r["origin_price_is_real"]) else t["est"])
        base = dict(food=FOOD_NAME[lang][food], county=county, ptype=PRICE_TYPE[lang][r["price_type"]], now=now,
                    m0=_month(r["origin_month"], lang))
        if season_only or pd.isna(r.get("range_low_kes")):
            s = t["price_nofc"].format(**base)
        else:
            s = t["price"].format(**base, f=_kes(r["forecast_price_kes"]), m1=_month(r["target_month"], lang),
                                  lo=_kes(r["range_low_kes"]), hi=_kes(r["range_high_kes"]))
            s += t["jump"] if bool(r["alert"]) else (t["no_jump_food"] if len(foods) == 1 else "")
            try:
                import confidence
                s += t["conf"].format(c=confidence.WORDS[lang][confidence.level(r)])
            except ImportError:
                pass
        phase = r.get("phase") if isinstance(r.get("phase"), str) and r.get("phase") in SEASON else "Normal"
        if season_only or len(foods) == 1:
            s += t["season"].format(msg=SEASON[phase][lang])
        out.append(s)
    return "\n\n".join(out) + "\n\n" + t["src_food"] if out else t["none"]


def ans_jumps(result, county, h, lang):
    t = T[lang]
    g = result[(result["county"] == county) & (result["horizon"] == h)]
    if g.empty:
        return t["none"]
    m1 = _month(g["target_month"].iloc[0], lang)
    foods = [FOOD_NAME[lang].get(f, f) for f in dict.fromkeys(g.loc[g["alert"].astype(bool), "commodity"])]
    s = t["jumps"].format(county=county, m1=m1, list=", ".join(foods)) if foods else t["no_jumps"].format(county=county, m1=m1)
    return s + "\n\n" + t["src_food"]


def ans_where_to_buy(result, county, foods, ptype, lang):
    """Nearby county at least 5% cheaper after transport: the same rule as the Price forecast page."""
    t = T[lang]
    tp, inputs = _transport()
    rates, pairs = inputs[0], inputs[3]
    vehicle = rates.index[2]                       # Flat-bed truck 5-7 t, the app's default
    qty = int(rates.loc[vehicle, "capacity_kg"])
    now = result[(result["horizon"] == 1) & (result["price_type"] == ptype) & result["origin_price_is_real"].astype(bool)]
    out = []
    for food in foods:
        real = now[now["commodity"] == food]
        here = real[real["county"] == county]
        est = False
        if here.empty:                                    # no recorded price here: use SokoRadar's estimate
            here = result[(result["horizon"] == 1) & (result["commodity"] == food) & (result["county"] == county)]
            here = here[here["price_type"] == ptype] if (here["price_type"] == ptype).any() else here
            est = True
        near = set(pairs.loc[pairs["county_a"] == county, "county_b"])
        cand = (real[real["county"].isin(near)][["county", "origin_price_kes"]]
                .rename(columns={"county": "county_b", "origin_price_kes": "price"}))
        name = FOOD_NAME[lang][food].lower() if lang == "en" else FOOD_NAME[lang][food]
        if here.empty or cand.empty:
            out.append(t["buy_none"].format(food=name, county=county))
            low = real.sort_values("origin_price_kes").head(3)
            if len(low):
                out[-1] += " " + t["cheapest"].format(food=FOOD_NAME[lang][food], ptype=PRICE_TYPE[lang][ptype],
                                                     m0=_month(low["origin_month"].iloc[0], lang),
                                                     list=", ".join(f"{r.county} KES {_kes(r.origin_price_kes)}" for r in low.itertuples()),
                                                     top="").split(". ")[0] + "."
            continue
        local = float(here["origin_price_kes"].iloc[0])
        pl = _kes(local) + (t["est"] if est else "")
        m0 = _month(here["origin_month"].iloc[0], lang)
        _, best = tp.advise(county, local, cand, qty, vehicle, inputs)
        c = cand.sort_values("price").iloc[0]
        if best is not None:
            out.append(t["buy"].format(food=name, best=best["county_b"], pb=_kes(best["price"]), pl=pl, county=county,
                                       m0=m0, tr=f"{best['transport']:,.1f}", save=_kes(best["net"] * qty)))
        elif local <= c["price"]:
            out.append(t["here_cheaper"].format(food=name, county=county, pl=pl, m0=m0, near=c["county_b"], pn=_kes(c["price"])))
        else:
            out.append(t["stay"].format(food=name, county=county, near=c["county_b"], pn=_kes(c["price"]), pl=pl))
    return "\n\n".join(out) + "\n\n" + t["src_buy"]


def ans_where_to_sell(result, county, foods, ptype, lang):
    """Nearby county that pays at least 5% more after transport (the farmer's side of where to buy)."""
    t = T[lang]
    tp, inputs = _transport()
    rates, pairs = inputs[0], inputs[3]
    vehicle = rates.index[2]
    qty = int(rates.loc[vehicle, "capacity_kg"])
    now = result[(result["horizon"] == 1) & (result["price_type"] == ptype) & result["origin_price_is_real"].astype(bool)]
    out = []
    for food in foods:
        real = now[now["commodity"] == food]
        here = real[real["county"] == county]
        est = False
        if here.empty:
            here = result[(result["horizon"] == 1) & (result["commodity"] == food) & (result["county"] == county)]
            here = here[here["price_type"] == ptype] if (here["price_type"] == ptype).any() else here
            est = True
        near = set(pairs.loc[pairs["county_a"] == county, "county_b"])
        cand = (real[real["county"].isin(near)][["county", "origin_price_kes"]]
                .rename(columns={"county": "county_b", "origin_price_kes": "price"}))
        name = FOOD_NAME[lang][food].lower() if lang == "en" else FOOD_NAME[lang][food]
        if here.empty or cand.empty:
            out.append(t["buy_none"].format(food=name, county=county))
            continue
        local = float(here["origin_price_kes"].iloc[0])
        pl = _kes(local) + (t["est"] if est else "")
        m0 = _month(here["origin_month"].iloc[0], lang)
        options, _ = tp.advise(county, local, cand, qty, vehicle, inputs)
        options = options.assign(sell_net=options["price"] - options["transport"] - local).sort_values(
            "sell_net", ascending=False)
        top = options.iloc[0]
        if top["sell_net"] >= 0.05 * local:
            out.append(t["sell"].format(food=name, best=top["county_b"], pb=_kes(top["price"]), pl=pl, county=county,
                                        m0=m0, tr=f"{top['transport']:,.1f}", gain=_kes(top["sell_net"] * qty)))
        elif options["price"].max() <= local:
            out.append(t["sell_here"].format(food=name, county=county, pl=pl, m0=m0))
        else:
            hi = options.sort_values("price", ascending=False).iloc[0]
            out.append(t["sell_stay"].format(food=name, county=county, near=hi["county_b"], pn=_kes(hi["price"]), pl=pl))
    return "\n\n".join(out) + "\n\n" + t["src_buy"]


def ans_cheapest_kenya(result, foods, ptype, lang):
    t = T[lang]
    now = result[(result["horizon"] == 1) & (result["price_type"] == ptype) & result["origin_price_is_real"].astype(bool)]
    out = []
    for food in foods:
        g = now[now["commodity"] == food].sort_values("origin_price_kes")
        if g.empty:
            continue
        low = ", ".join(f"{r.county} KES {_kes(r.origin_price_kes)}" for r in g.head(3).itertuples())
        top = ", ".join(f"{r.county} KES {_kes(r.origin_price_kes)}" for r in g.tail(2).iloc[::-1].itertuples())
        out.append(t["cheapest"].format(food=FOOD_NAME[lang][food], ptype=PRICE_TYPE[lang][ptype],
                                        m0=_month(g["origin_month"].iloc[0], lang), list=low, top=top))
    return "\n\n".join(out) + "\n\n" + t["src_food"] if out else t["none"]


def ans_drought_list(raw, lang):
    t = T[lang]
    _, vci = _vci(raw)
    a = vci[vci["county"].isin(ARID)].sort_values("month").groupby("county").tail(1).sort_values("vci3")
    m = _month(a["month"].max(), lang)
    dry = a[a["vci3"] < 35]
    if len(dry):
        s = t["drought_list"].format(m=m, list=", ".join(f"{r.county} {r.vci3:.0f}" for r in dry.itertuples()))
    else:
        s = t["no_drought"].format(m=m, list=", ".join(f"{r.county} {r.vci3:.0f}" for r in a.head(3).itertuples()))
    return s + "\n\n" + t["src_lv"]


def ans_livestock(raw, county, lang):
    t = T[lang]
    if county not in ARID:
        return t["not_arid"].format(list=", ".join(ARID))
    pastoral, vci = _vci(raw)
    g = vci[vci["county"] == county].sort_values("month")
    now, prev = g["vci3"].iloc[-1], g["vci3"].iloc[-2]
    _, signal, _ = pastoral.herder_signal(now, prev, None, None)
    s = t["signal"].format(county=county, m=_month(g["month"].iloc[-1], lang), signal=SIGNAL[signal][lang],
                           why=WHY[signal][lang], v=f"{now:.0f}", p=f"{prev:.0f}")
    lv = _livestock(raw)
    if not lv.empty:
        x = lv[(lv["county"] == county) & lv["goat_kes"].notna()].sort_values("month")
        if not x.empty:
            last = x.iloc[-1]
            more = ""
            if pd.notna(last.get("cattle_kes")):
                more += {"en": ", cattle KES ", "sw": ", ng'ombe KES ", "so": ", Lo'da KES "}[lang] + _kes(last["cattle_kes"])
            if pd.notna(last.get("camel_kes")):
                more += {"en": ", camel KES ", "sw": ", ngamia KES ", "so": ", Geela KES "}[lang] + _kes(last["camel_kes"])
            s += t["lv"].format(m=_month(last["month"] + "-01", lang), goat=_kes(last["goat_kes"]), more=more)
            if pd.notna(last.get("maize_kes_kg")) and last["maize_kes_kg"] > 0:
                s += t["tot"].format(kg=f"{last['goat_kes'] / last['maize_kes_kg']:.0f}")
    return s + t["decide"] + "\n\n" + t["src_lv"]


def has_lang_hint(question):
    q = " " + re.sub(r"[?!.,]", " ", question.lower()) + " "
    return any(h in q for h in SO_HINTS + SW_HINTS + EN_HINTS)


def ans_livestock_overview(raw, lang):
    """Every arid county's sell or hold signal and goat price, for livestock questions that name no county."""
    t = T[lang]
    pastoral, vci = _vci(raw)
    lv = _livestock(raw)
    rows = []
    for c in ARID:
        g = vci[vci["county"] == c].sort_values("month")
        if len(g) < 2:
            continue
        _, signal, _ = pastoral.herder_signal(g["vci3"].iloc[-1], g["vci3"].iloc[-2], None, None)
        goat = ""
        if not lv.empty:
            x = lv[(lv["county"] == c) & lv["goat_kes"].notna()].sort_values("month")
            if not x.empty:
                goat = f", {LV_GOAT[lang]} KES {_kes(x['goat_kes'].iloc[-1])}"
        rows.append(f"{c}: {SIGNAL[signal][lang]}{goat}")
    m = _month(vci["month"].max(), lang)
    return LV_INTRO[lang].format(m=m) + "; ".join(rows) + "." + t["decide"] + "\n\n" + t["src_lv"]


def free_answer(question, result, raw, default_county, lang=None):
    """The smart assistant: reads the question with keyword rules and answers from SokoRadar's numbers.
    lang: the language to answer in when the question itself gives no clue (the language of the last question)."""
    lang = detect_lang(question) if (lang is None or has_lang_hint(question)) else lang
    t = T[lang]
    q = " " + re.sub(r"[?!.,]", " ", question.lower()) + " "
    named = find_counties(question, sorted(set(result["county"]) | set(ARID)))
    county = named[0] if named else default_county
    foods = find_foods(question)
    ptype = "Wholesale" if _has(q, WHOLESALE_WORDS) else "Retail"
    h = find_horizon(question, result)
    greet = t["greet"] if _has(q, [f" {w} " for w in GREET_WORDS]) else ""

    for want, words in LANG_ASK.items():                  # "can we chat in Somali?" -> yes, in that language
        if _has(q, words) and not foods and not named:
            return {"so": "Haa! Af Soomaali waad igu weydiin kartaa. Waxaad rabto, macmiil? ", "sw": "Ndiyo! Unaweza kuniuliza kwa Kiswahili. "}[want] \
                + T[want]["help"]
    if _has(q, ACCURACY_WORDS):
        return greet + t["accuracy"]
    if _has(q, SMS_WORDS):
        return greet + t["sms"]
    if _has(q, SELL_WORDS) and foods and not _has(q, LIVESTOCK_WORDS):
        return greet + ans_where_to_sell(result, county, foods, ptype, lang)
    notes = explainers.find(question)
    if notes and explainers.is_why(question):
        extra = ""
        if foods and named:
            extra = "\n\n" + ans_price(result, county, foods, ptype, h, lang).rsplit("\n\n", 1)[0]
        return greet + notes[0][lang] + extra + "\n\n" + explainers.SOURCE[lang]
    if _has(q, BUY_WORDS) and not _has(q, SELL_WORDS):
        if _has(q, KENYA_WORDS) or not named:
            return greet + ans_cheapest_kenya(result, foods or ["Dry Maize"], ptype, lang)
        return greet + ans_where_to_buy(result, county, foods or ["Dry Maize"], ptype, lang)
    if _has(q, HEAT_WORDS) and not foods:
        return greet + ans_heat(raw, named, lang)
    if _has(q, DROUGHT_WORDS) and not named and not foods:
        return greet + ans_drought_list(raw, lang)
    if (_has(q, LIVESTOCK_WORDS) or _has(q, DROUGHT_WORDS) or _has(q, SELL_WORDS)) and not foods:
        if not named and county not in ARID:
            return greet + ans_livestock_overview(raw, lang)
        return greet + ans_livestock(raw, county, lang)
    if _has(q, SEASON_WORDS):
        return greet + ans_price(result, county, foods or FOODS, ptype, h, lang, season_only=True)
    if _has(q, JUMP_WORDS) and not foods:
        return greet + ans_jumps(result, county, h, lang)
    if not foods and not named:
        if notes:
            return greet + notes[0][lang] + "\n\n" + explainers.SOURCE[lang]
        return greet + t["help"]
    return greet + ans_price(result, county, foods or FOODS, ptype, h, lang)


# ---------------------------------------------------------------- AI mode (only with a free Groq key)
def _api_key():
    try:
        return st.secrets["GROQ_API_KEY"]
    except Exception:
        return None


@st.cache_resource
def _daily_counter():
    return {"day": None, "n": 0}


def data_sheet(question, facts, result, raw, county):
    """The numbers the AI may use: what the smart assistant found, plus the county's prices and the drought list
    when the rules did not understand the question, so the AI can still answer from real data."""
    sheet = [facts]
    if facts.startswith((T["en"]["help"][:20], T["en"]["none"][:20])) or "SokoRadar has no numbers" in facts:
        named = find_counties(question, sorted(set(result["county"]) | set(ARID)))
        c = named[0] if named else county
        sheet.append(ans_price(result, c, FOODS, "Retail", 1, "en"))
        try:
            sheet.append(ans_drought_list(raw, "en"))
            sheet.append(ans_livestock_overview(raw, "en"))
        except Exception:
            pass
    for n in explainers.find(question):
        sheet.append(f"Background ({n['id']}): {n['en']} {n['more']}")
    return "\n\n".join(sheet)


LANG_NAME = {"en": "English", "sw": "Swahili", "so": "Somali"}


def looks_wrong(answer, sheet):
    """Catch an AI reply that ignored the numbers it was given, so the checked answer is shown instead."""
    a = answer.lower()
    if not a or "data sheet" in a or "facts" in a:
        return True
    return "KES" in sheet and "KES" not in answer and not sheet.startswith(tuple(T[l]["help"][:20] for l in T))


def ask_ai(key, question, sheet, lang="en"):
    body = {"model": MODEL, "temperature": 0.2, "max_completion_tokens": 1200,
            "messages": [{"role": "system", "content": SYSTEM},
                         {"role": "user", "content": f"FACTS:\n{sheet}\n\nANSWER IN: {LANG_NAME[lang]}\n\nQUESTION: {question}"}]}
    headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
    r = requests.post(API_URL, headers=headers, json={**body, "reasoning_effort": "low", "include_reasoning": False},
                      timeout=30)
    if r.status_code == 400:                      # older settings not accepted: try the plain request
        r = requests.post(API_URL, headers=headers, json=body, timeout=30)
    if r.status_code != 200:
        raise RuntimeError(f"AI service error {r.status_code}")
    text = (r.json()["choices"][0]["message"].get("content") or "").strip()
    return re.sub(r"\*\*|^#+ ", "", text, flags=re.M)      # plain text in the bubble


# ---------------------------------------------------------------- the page (plain bubbles, no avatars)
CSS = """
<style>
.ask-q {margin: 18px 0 6px auto; max-width: 85%; width: fit-content; padding: 10px 14px; border-radius: 14px 14px 4px 14px;
        background: rgba(242,165,65,0.18); border: 1px solid rgba(242,165,65,0.45); font-weight: 600;}
.ask-a {margin: 0 0 4px 0; max-width: 92%; padding: 12px 16px; border-radius: 14px 14px 14px 4px;
        background: rgba(46,160,96,0.14); border: 1px solid rgba(46,160,96,0.40); line-height: 1.5;}
.ask-a small {display: block; margin-top: 8px; opacity: 0.75;}
</style>
"""


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("$", "&#36;")


def _show(turn):
    st.markdown(f'<div class="ask-q">{_esc(turn["q"])}</div>', unsafe_allow_html=True)
    parts = turn["a"].strip().split("\n\n")
    src = ""
    if len(parts) > 1 and parts[-1].split(":")[0] in ("Source", "Chanzo", "Xigasho"):
        src = parts.pop()
    html = "<br><br>".join(_esc(p) for p in parts) + (f"<small>{_esc(src)}</small>" if src else "")
    st.markdown(f'<div class="ask-a">{html}</div>', unsafe_allow_html=True)


def ask_tab(result, raw, county):
    st.markdown(CSS, unsafe_allow_html=True)
    st.subheader("Ask SokoRadar")
    st.caption("Ask about food prices, where to buy, livestock or drought, in Swahili, Somali or English. "
               "Answers come only from SokoRadar's forecasts, KAMIS prices, NDMA bulletins and satellite data.")

    st.session_state.setdefault("ask_history", [])
    st.session_state.setdefault("ask_count", 0)

    cols = st.columns(2)
    picked = None
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 2].button(ex, key=f"ask_ex_{i}", use_container_width=True):
            picked = ex

    for turn in st.session_state.ask_history:
        _show(turn)

    typed = st.chat_input("Uliza / Weydii / Ask a question")
    question = (typed or picked or "").strip()[:300]
    if not question:
        return

    key = _api_key()
    counter = _daily_counter()
    today = dt.date.today().isoformat()
    if counter["day"] != today:
        counter["day"], counter["n"] = today, 0

    lang = detect_lang(question) if has_lang_hint(question) else st.session_state.get("ask_lang", "en")
    st.session_state["ask_lang"] = lang
    facts = free_answer(question, result, raw, county, lang)
    answer = facts
    asks_language = any(_has(question.lower(), w) for w in LANG_ASK.values())
    if (key and lang != "so" and not asks_language and st.session_state.ask_count < PER_SESSION
            and counter["n"] < PER_DAY):
        with st.spinner("Thinking..."):
            try:
                sheet = data_sheet(question, facts, result, raw, county)
                answer = ask_ai(key, question, sheet, lang)
                if looks_wrong(answer, sheet):
                    answer = facts
                st.session_state.ask_count += 1
                counter["n"] += 1
            except Exception:
                answer = facts

    turn = {"q": question, "a": answer}
    st.session_state.ask_history.append(turn)
    _show(turn)                       # shown straight away, no second page run
