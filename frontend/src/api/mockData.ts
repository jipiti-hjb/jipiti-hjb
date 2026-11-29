import type { Case, CaseLevelCheck, ClinicalDocument, EvidenceSpan } from '../types/domain';

function spanFromPhrase(docId: string, content: string, phrase: string): EvidenceSpan {
  const start = content.indexOf(phrase);
  if (start === -1) {
    return { docId, text: phrase, charStart: null, charEnd: null };
  }
  return { docId, text: phrase, charStart: start, charEnd: start + phrase.length };
}

interface RawMockRecord {
  id: string;
  dateRaw: string;
  dayOffset: number;
  dayLabel: string;
  timeLabel: string;
  docType: string;
  docTitle: string;
  ward: string;
  content: string;
  findings: Array<{
    id: string;
    trafficLight: 'green' | 'yellow' | 'red';
    tag: string;
    eventId: string;
    eventLabel?: string;
    title: string;
    footnote?: string;
    relatedDocId?: string;
    relatedDocLabel?: string;
    phrases: string[];
    proposedGrade?: '0' | 'I' | 'II' | 'IIIa' | 'IIIb' | 'IVa' | 'IVb' | 'V';
    proposedSummary?: string;
    options?: Array<{
      label: string;
      grade: '0' | 'I' | 'II' | 'IIIa' | 'IIIb' | 'IVa' | 'IVb' | 'V' | null;
      summary: string;
      sameEvent?: boolean;
    }>;
  }>;
}

const RAW_SYN_0004_RECORDS: RawMockRecord[] = [
  {
    id: 'doc_51',
    dateRaw: 'D+24 11:44:00',
    dayOffset: 24,
    dayLabel: 'Den +24',
    timeLabel: '11:44',
    docType: 'INP.ZaverecnaZprava',
    docTitle: 'Závěrečná zpráva',
    ward: 'Chirurgická klinika',
    content:
      'ZÁVĚREČNÁ ZPRÁVA\n**************** [ Základní údaje o pobytu na útvaru ] ****************\n\nPacient:  SYN-0004 ([muž, 56 let])  Zdr.poj.: [ANON]\nbytem:   [ADRESA]\nhospitalizován od: D-2  do: D+24\n\nOperační výkon: ANO\n\nDG: C250 adenoCa hlavy pankreatu\n                  Gastroezofageální reflux\n\nPRŮBĚH HOSPITALIZACE:\n Pacient přijat plánovaně k operačnímu řešení. Dne D+0 provedena pylorus šetřící pankreatoduodenektomie, peroperačně bez komplikací. V pooperačním průběhu: D+7 absces v subhepatiu, CT navigovaná perkutánní drenáž v LA, ATB. Následně stav stabilizován, rána se hojí, dieta tolerována, mobilní.\n\nOPERACE:\n  Datum: D+0\n  Název: Pancreatoduodenectomia - pylorus preserving\n\nDOPORUČENÍ DALŠÍ PÉČE:\nKontrola u praktického lékaře do 3 dnů. Chirurgická kontrola v ambulanci D+38, kdy výsledek histologie a onkologické konzilium.\nMedikace: LMWH profylaxe do 28 dnů od operace, Kreon k jídlu, PPI.\nDieta: šetřící, častěji menší porce\nRehabilitace: plně\n\nNemocný PROPUŠTĚN domů\n\n***************** [ Ostatní údaje o pobytu na útvaru ] ****************\nANAMNÉZA:\nRA: matka zemřela na ca prsu v 85 letech, otec zemřel na IM v 79 letech\nOA: adenoCa hlavy pankreatu po neoadjuvantní CHT (FOLFIRINOX)\n    Gastroezofageální reflux\nOperace: st.p. hysterektomii\nÚrazy: fr. předloktí v dětství\nFA: Controloc 20 mg 1-0-0\nAbusus: nekouří, alkohol příležitostně\nPSA: SD, dříve prodavačka, žije sám\nFF: nechutenství, úbytek hmotnosti 2 kg\nPL: MUDr.\nAlergie: neguje\n\nVYŠETŘENÍ:\nVÝSLEDKY BIOCHEMIE/HEMATOLOGIE:\nCRP : Vst.(6) Výst.(59) Min.(8) Max.(188); Leu : Vst.(5,7) Výst.(7,8) Min.(6,8) Max.(17,4); HGB : Vst.(122) Výst.(101) Min.(101) Max.(147); Kreat : Vst.(95) Výst.(100) Min.(64) Max.(74); Bi-cel : Vst.(12) Výst.(9) Min.(10) Max.(44); AMS : Vst.(1,0) Výst.(0,4) Min.(0,5) Max.(2,9); Na : Vst.(138) Výst.(137) Min.(134) Max.(141); K : Vst.(4,0) Výst.(4,5) Min.(3,5) Max.(5,2); Urea : Vst.(7,3) Výst.(6,3) Min.(3,5) Max.(8,2); ALT : Vst.(1,6) Výst.(0,7) Min.(0,2) Max.(0,8); GGT : Vst.(9,5) Výst.(3,8) Min.(0,7) Max.(6,7); Albumin : Vst.(39,7) Výst.(35,1) Min.(27,2) Max.(43,4); PLT : Vst.(287) Výst.(436) Min.(126) Max.(460); INR : Vst.(1,0) Výst.(1,0) Min.(1,0) Max.(1,2); Glukóza : Vst.(7,1) Výst.(7,4) Min.(5,1) Max.(15,1)\n\nDne: D+24 10:54\nMUDr.     MUDr.      MUDr.\nzástupce přednosty    ved. lékař    ošetřující lékař',
    findings: [
      {
        id: 'ann_d24_1',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'CT navigovaná perkutánní drenáž v LA (Clavien-Dindo IIIa)',
        phrases: ['D+7 absces v subhepatiu, CT navigovaná perkutánní drenáž v LA, ATB'],
        proposedGrade: 'IIIa',
        proposedSummary: 'CT drenáž abscesu v LA',
      },
    ],
  },
  {
    id: 'doc_46',
    dateRaw: 'D+23 07:48:00',
    dayOffset: 23,
    dayLabel: 'Den +23',
    timeLabel: '07:48',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+23\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. cítí se dobře, bolesti mírné. Obj.: afebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 2617/1895, diuréza 1317 ml.\nLab.: CRP 48, leu 12,2, Hb 103, vnitřní prostředí kompenzované.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: nadále sledování, RHB.',
    findings: [],
  },
  {
    id: 'doc_45',
    dateRaw: 'D+22 06:02:00',
    dayOffset: 22,
    dayLabel: 'Den +22',
    timeLabel: '06:02',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+22\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bolesti v ráně tlumené analgetiky. Obj.: afebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 3373/2657, diuréza 1074 ml.\nLab.: CRP 55, leu 11,1, Hb 117, vnitřní prostředí kompenzované.\nPřechodně subfebrilie 37,7 °C, bez terapie, odeznívá.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_44',
    dateRaw: 'D+21 05:55:00',
    dayOffset: 21,
    dayLabel: 'Den +21',
    timeLabel: '05:55',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+21\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bolesti v ráně tlumené analgetiky. Obj.: afebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 2553/2288, diuréza 1679 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: mobilizace, RHB, postupná perorální zátěž.',
    findings: [],
  },
  {
    id: 'doc_43',
    dateRaw: 'D+20 06:21:00',
    dayOffset: 20,
    dayLabel: 'Den +20',
    timeLabel: '06:21',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+20\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. zcela bez potíží. Obj.: afebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, klidné, peristaltika přítomna, rána hojí se.\nBT 3034/2882, diuréza 2343 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: nadále sledování, RHB.',
    findings: [],
  },
  {
    id: 'doc_42',
    dateRaw: 'D+19 07:56:00',
    dayOffset: 19,
    dayLabel: 'Den +19',
    timeLabel: '07:56',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+19\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. zcela bez potíží. Obj.: afebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 3455/2203, diuréza 2396 ml.\nLab.: CRP 41, leu 7,7, Hb 101, vnitřní prostředí kompenzované.\nKontrolní CT bez reziduální kolekce, drén extrahován, afebrilní.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_41',
    dateRaw: 'D+18 20:46:00',
    dayOffset: 18,
    dayLabel: 'Den +18',
    timeLabel: '20:46',
    docType: 'RIS.Nalez',
    docTitle: 'Radiologický nález',
    ward: 'Radiologie',
    content:
      'CT břicha s k.l.\n\nStav po resekci pankreatu, anastomózy bez známek úniku kontrastní látky, bez organizovaných kolekcí, drobné množství volné tekutiny pooperačně.\n\nZávěr: bez známek komplikace.\n\nMUDr.',
    findings: [],
  },
  {
    id: 'doc_38',
    dateRaw: 'D+18 06:13:00',
    dayOffset: 18,
    dayLabel: 'Den +18',
    timeLabel: '06:13',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+18\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: febrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána klidná.\nBT 1959/1775, diuréza 2290 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 600 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 350 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: pokračovat v nastavené terapii.',
    findings: [
      {
        id: 'ann_d18_1',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'Pokračující drenáž z D+7, nebo nová intervence?',
        phrases: ['Po drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 600 ml hnisu'],
        options: [
          {
            label: 'Pokračování stávající drenáže z D+7 (stejná událost)',
            grade: 'IIIa',
            sameEvent: true,
            summary: 'Pokračující drenáž (stejná kaskáda)',
          },
          {
            label: 'Nová samostatná CT reintervence v LA',
            grade: 'IIIa',
            sameEvent: false,
            summary: 'Opakovaná CT drenáž v LA',
          },
          {
            label: 'Pouze úprava ATB bez zákroku',
            grade: 'II',
            sameEvent: true,
            summary: 'Změna ATB terapie',
          },
        ],
      },
    ],
  },
  {
    id: 'doc_37',
    dateRaw: 'D+17 06:13:00',
    dayOffset: 17,
    dayLabel: 'Den +17',
    timeLabel: '06:13',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+17\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bez větších změn. Obj.: febrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 2376/2147, diuréza 1039 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 150 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 60 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: nadále sledování, RHB.',
    findings: [],
  },
  {
    id: 'doc_36',
    dateRaw: 'D+16 05:37:00',
    dayOffset: 16,
    dayLabel: 'Den +16',
    timeLabel: '05:37',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+16\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. cítí se slabší. Obj.: afebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 3418/1756, diuréza 2126 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 250 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 200 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_35',
    dateRaw: 'D+15 06:45:00',
    dayOffset: 15,
    dayLabel: 'Den +15',
    timeLabel: '06:45',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+15\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: febrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, klidné, peristaltika přítomna, rána bez sekrece.\nBT 2495/2891, diuréza 2315 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 250 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 60 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: mobilizace, RHB, postupná perorální zátěž.',
    findings: [],
  },
  {
    id: 'doc_34',
    dateRaw: 'D+14 06:58:00',
    dayOffset: 14,
    dayLabel: 'Den +14',
    timeLabel: '06:58',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+14\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: subfebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána klidná.\nBT 2068/929, diuréza 1911 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 300 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 200 ml.\nDoplňková PN (SmofKabiven) do plného zatížení enterální výživou.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: terapie beze změn.',
    findings: [],
  },
  {
    id: 'doc_33',
    dateRaw: 'D+13 05:47:00',
    dayOffset: 13,
    dayLabel: 'Den +13',
    timeLabel: '05:47',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+13\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: subfebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 3560/1872, diuréza 2025 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 150 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 120 ml.\nATB profylaxe ukončena, bez známek infekce.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_32',
    dateRaw: 'D+12 06:24:00',
    dayOffset: 12,
    dayLabel: 'Den +12',
    timeLabel: '06:24',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+12\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. cítí se slabší. Obj.: subfebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána klidná.\nBT 2506/2261, diuréza 1763 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 150 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 40 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: mobilizace, RHB, postupná perorální zátěž.',
    findings: [],
  },
  {
    id: 'doc_31',
    dateRaw: 'D+11 06:33:00',
    dayOffset: 11,
    dayLabel: 'Den +11',
    timeLabel: '06:33',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+11\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: subfebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 3307/2861, diuréza 1553 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 450 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 60 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: terapie beze změn.',
    findings: [],
  },
  {
    id: 'doc_30',
    dateRaw: 'D+10T10:22:00',
    dayOffset: 10,
    dayLabel: 'Den +10',
    timeLabel: '10:22',
    docType: 'LAB.Metoda',
    docTitle: 'Mikrobiologie / Lab',
    ward: 'Mikrobiologie',
    content:
      'Odebráno: D+7-09:39\nMateriál: sekret z drénu\nAerobní kultivace:\n  # Enterococcus faecalis\n  # Klebsiella pneumoniae\nANTIBIOGRAM: viz příloha\n--------------------------------------------------------------------------',
    findings: [
      {
        id: 'ann_d10_lab',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'Pozitivní kultivace ze sekretu drénu (součást Události 1)',
        phrases: ['# Enterococcus faecalis\n  # Klebsiella pneumoniae'],
        proposedGrade: 'II',
        proposedSummary: 'Kultivace drénu (ATB)',
      },
    ],
  },
  {
    id: 'doc_28',
    dateRaw: 'D+10 06:29:00',
    dayOffset: 10,
    dayLabel: 'Den +10',
    timeLabel: '06:29',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+10\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bez větších změn. Obj.: subfebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 3199/2117, diuréza 1737 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 80 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 60 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_27',
    dateRaw: 'D+9 06:33:00',
    dayOffset: 9,
    dayLabel: 'Den +9',
    timeLabel: '06:33',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+9\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: subfebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 3337/1542, diuréza 2038 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 300 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 350 ml.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: pokračovat v nastavené terapii.',
    findings: [],
  },
  {
    id: 'doc_26',
    dateRaw: 'D+8 06:02:00',
    dayOffset: 8,
    dayLabel: 'Den +8',
    timeLabel: '06:02',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+8\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. cítí se slabší. Obj.: afebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho měkké, klidné, peristaltika přítomna, rána bez sekrece.\nBT 2542/1432, diuréza 1290 ml.\nPo drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 450 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti), z drénu 40 ml.\nAmyláza v drénu 0,9 µkat/l, méně než trojnásobek sérové hodnoty - bez známek píštěle.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: terapie beze změn.',
    findings: [
      {
        id: 'ann_d8_1',
        trafficLight: 'green',
        tag: 'Návrh modelu',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'CT drenáž v LA a Tazocin i.v. (Clavien-Dindo IIIa)',
        footnote:
          'Pozn.: u perkutánní CT drenáže bez uvedení CA pravidlový engine předpokládá lokální anestezii (IIIa).',
        phrases: [
          'Po drenáži pod CT kontrolou v LA (pigtail 10F) evakuováno 450 ml hnisu, kultivace, ATB (Tazocin 4,5 g i.v. á 8 h, dle citlivosti)',
        ],
        proposedGrade: 'IIIa',
        proposedSummary: 'CT drenáž v LA + Tazocin i.v.',
      },
    ],
  },
  {
    id: 'doc_25',
    dateRaw: 'D+7 15:13:00',
    dayOffset: 7,
    dayLabel: 'Den +7',
    timeLabel: '15:13',
    docType: 'RIS.Nalez',
    docTitle: 'Radiologický nález',
    ward: 'Radiologie',
    content:
      'CT břicha s k.l.\n\nV subhepatiu ohraničená kolekce s plynem a sycením stěny, rozměr cca 64x22 mm, v kontaktu s anastomózou.\n\nZávěr: absces v subhepatiu, vhodný k perkutánní drenáži.\n\nMUDr.',
    findings: [],
  },
  {
    id: 'doc_22',
    dateRaw: 'D+7 06:50:00',
    dayOffset: 7,
    dayLabel: 'Den +7',
    timeLabel: '06:50',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+7\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. udává bolesti břicha. Obj.: afebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, klidné, peristaltika přítomna, rána hojí se.\nBT 1966/1168, diuréza 2276 ml.\nFebrilie 38,5 °C, tlak v epigastriu, CRP 317, leu 23,0. CT břicha: ohraničená kolekce 4,9 cm v subhepatiu s plynovými bublinkami - absces. Indikována CT navigovaná drenáž.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: terapie beze změn.',
    findings: [
      {
        id: 'ann_d7_red',
        trafficLight: 'red',
        tag: 'Rozpor',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'Rozpor v tělesné teplotě v téže zprávě',
        relatedDocId: 'doc_25',
        relatedDocLabel: 'Otevřít související CT nález (Den +7, 15:13)',
        phrases: ['Obj.: afebrilní', 'Febrilie 38,5 °C'],
        options: [
          {
            label: 'Febrilie 38,5 °C (odpovídá CRP 317 a CT nálezu)',
            grade: null,
            summary: 'Potvrzeny febrilie 38,5 °C',
          },
          {
            label: 'Obj.: afebrilní (starší záznam)',
            grade: null,
            summary: 'Afebrilní',
          },
        ],
      },
      {
        id: 'ann_d7_amb',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_abscess',
        eventLabel: 'Událost 1 · Absces v subhepatiu',
        title: 'Candidate Set {IIIa, IIIb}: typ anestezie u indikované CT drenáže',
        phrases: ['Indikována CT navigovaná drenáž'],
        options: [
          { label: 'Lokální anestezie (LA)', grade: 'IIIa', summary: 'CT drenáž v LA' },
          { label: 'Celková anestezie (CA)', grade: 'IIIb', summary: 'CT drenáž v CA' },
          { label: 'Zatím pouze indikace bez výkonu', grade: '0', summary: 'Zatím neprovedeno' },
        ],
      },
    ],
  },
  {
    id: 'doc_21',
    dateRaw: 'D+6 07:56:00',
    dayOffset: 6,
    dayLabel: 'Den +6',
    timeLabel: '07:56',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+6\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bez obtíží. Obj.: afebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána klidná.\nBT 2385/2591, diuréza 1706 ml.\nPeroperačně podána 1 TU erymasy, nyní Hb stabilní.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: kašovitá dieta, kontrola glykemií.',
    findings: [],
  },
  {
    id: 'doc_20',
    dateRaw: 'D+5 06:49:00',
    dayOffset: 5,
    dayLabel: 'Den +5',
    timeLabel: '06:49',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+5\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. zcela bez potíží. Obj.: afebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 3106/1227, diuréza 2315 ml.\nLab.: CRP 28, leu 7,0, Hb 121, vnitřní prostředí kompenzované.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: extrakce drénů.',
    findings: [],
  },
  {
    id: 'doc_19',
    dateRaw: 'D+4 05:01:00',
    dayOffset: 4,
    dayLabel: 'Den +4',
    timeLabel: '05:01',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+4\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bolesti v ráně tlumené analgetiky. Obj.: afebrilní, oběhově stabilní, dýchání sklípkové čisté, břicho měkké, citlivé v okolí rány, peristaltika přítomna, rána hojí se.\nBT 1818/1319, diuréza 2041 ml, z drénů 102 a 97 ml serózní sekrece.\nLab.: CRP 50, leu 11,1, Hb 124, vnitřní prostředí kompenzované.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: pasáž GIT obnovena, tekutá dieta, extrakce epidurálního katetru.',
    findings: [],
  },
  {
    id: 'doc_18',
    dateRaw: 'D+3 05:51:00',
    dayOffset: 3,
    dayLabel: 'Den +3',
    timeLabel: '05:51',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Standardní oddělení',
    content:
      'EPIKRÍZA: D+3\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bolesti v ráně tlumené analgetiky. Obj.: afebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho mírně meteoristické, peristaltika přítomna, rána bez sekrece.\nBT 2088/1405, diuréza 1474 ml, z drénů 102 a 36 ml serózní sekrece, amyláza z drénu negativní.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: standardní oddělení. Plán: extrakce NGS, čaj po lžičkách; překlad na standardní oddělení.',
    findings: [],
  },
  {
    id: 'doc_17',
    dateRaw: 'D+2 05:54:00',
    dayOffset: 2,
    dayLabel: 'Den +2',
    timeLabel: '05:54',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+2\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. zcela bez potíží. Obj.: afebrilní, oběhově stabilní, dýchání čisté bilat., břicho měkké, klidné, peristaltika přítomna, rána klidná.\nBT 2964/2374, diuréza 903 ml, z drénů 48 a 76 ml serózní sekrece, z NGS 220 ml.\nPeroperačně podána 1 TU erymasy, nyní Hb stabilní.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: nadále sledování, RHB.',
    findings: [
      {
        id: 'ann_d2_amb',
        trafficLight: 'yellow',
        tag: 'Nejistota',
        eventId: 'evt_transfusion',
        eventLabel: 'Událost 2 · Krevní transfuze (samostatná)',
        title: 'Candidate Set {0, II}: peroperační vs. pooperační transfuze',
        phrases: ['Peroperačně podána 1 TU erymasy, nyní Hb stabilní.'],
        options: [
          {
            label: 'Peroperační podání (není pooperační komplikace)',
            grade: '0',
            summary: 'Peroperační podání (bez komplikace)',
          },
          {
            label: 'Pooperační krevní transfuze (samostatná událost)',
            grade: 'II',
            summary: 'Pooperační transfuze 1 TU EBR',
          },
        ],
      },
    ],
  },
  {
    id: 'doc_16',
    dateRaw: 'D+1 05:00:00',
    dayOffset: 1,
    dayLabel: 'Den +1',
    timeLabel: '05:00',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+1\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nSubj. bolesti v ráně tlumené analgetiky. Obj.: afebrilní, oběhově stabilní, dýchání bazálně oslabené, břicho mírně meteoristické, rána klidná.\nBT 2297/2248, diuréza 1158 ml, z drénů 56 a 14 ml serózní sekrece, z NGS 220 ml.\nLab.: CRP 126, leu 11,7, Hb 112, vnitřní prostředí kompenzované.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: zahájení EV cestou NJS 10 ml/h, vertikalizace, dechová RHB.',
    findings: [],
  },
  {
    id: 'doc_15',
    dateRaw: 'D+0 07:00:00',
    dayOffset: 0,
    dayLabel: 'Den +0',
    timeLabel: '07:00',
    docType: 'OPE.Protokol',
    docTitle: 'Operační protokol',
    ward: 'Operační sál',
    content:
      'O P E R A Č N Í   P R O T O K O L\n\nPříjmení a jméno pacienta      : SYN-0004 [ID]\n              Rodné číslo      : [muž, 56 let]\n              Číslo chorobopisu: [ID]\n\n   Operatér    : MUDr.\n1. asistent    : MUDr.\n2. asistent    : MUDr.\n\nSestra 1       :\nSestra 2       :\n\nAnesteziolog   : MUDr.\nAnest. sestra  :\n\nOperační diagnóza : C250  adenoCa hlavy pankreatu\n\nNázev operace :\nPancreatoduodenectomia - pylorus preserving\n\nDruh operace: aseptická\nTyp operace : plánovaná\nPoloha pac. : na zádech\nKrev. ztráta: 300 ml\n_________________________________________________________________________\nOperační nález:\nV celkové anestezii horní střední laparotomie. Dutina břišní bez ascitu, bez známek generalizace. Ve shodě s předoperačním CT nalezena rezistence v hlavě pankreatu.\n\nVelikost tumoru (mm): 45x42x35\nInfiltrace duodena (A/N): N\nInfiltrace VMS/VP (A/N): N\nInfiltrace AMS (A/N): N\nVzdálené meta (A/N): N\nCharakter pankreatu: tuhý\nPrůměr Wirsungu (mm): 7\n\nResekční fáze:\nKocherův manévr, preparace hepatoduodenálního ligamenta, cholecystektomie. Transekce duodena za pylorem staplerem, transekce pankreatu v oblasti krčku harmonickým skalpelem. Resekční linie pankreatu a choledochu ad kryo - bez nádorové infiltrace. Resekce proc. uncinatus od AMS, lymfadenektomie.\n\nRekonstrukční fáze:\nRekonstrukce: pankreatojejunoanastomóza (PJA) duct-to-mucosa, hepatikojejunoanastomóza jednotlivými stehy PDS 5/0, duodenojejunoanastomóza antekolicky. Zavedena NJS k časné enterální výživě. Drény: 1x k anastomózám.\nATB profylaxe: cefazolin 2 g i.v. při úvodu.\nOperační materiál souhlasí. Sutura laparotomie po vrstvách, kůže stehy.\n\nHistologie: 1 - resekát, 2 - resekční linie pankreatu, 3 - uzliny\n\nCelková délka operace   :  200 min.\n_________________________________________________________________________\nVýkony a léčiva:\n0  51654     HEMIPANKREATODUODENEKTOMIE (WHIPPLE)                1.00',
    findings: [],
  },
  {
    id: 'doc_14',
    dateRaw: 'D+0 06:45:00',
    dayOffset: 0,
    dayLabel: 'Den +0',
    timeLabel: '06:45',
    docType: 'INP.Epikriza',
    docTitle: 'Epikríza',
    ward: 'Chirurgická JIP',
    content:
      'EPIKRÍZA: D+0\nZákl. dg:C250  ZN - hlava slinivky břišní [caput pancreatis]\n\nDg. souhrn:\nGastroezofageální reflux\nSt.p. hysterektomii\n\nEpikríza:\nPřivezen z COS po pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu, peroperačně bez komplikací, krevní ztráta 300 ml. Vzbuzen, spontánně ventiluje, oběhově stabilní, z drénů minimální odpady, NGS in situ, diuréza přiměřená.\n\nEPIKRÍZA: D+0 pylorus šetřící pankreatoduodenektomie pro adenoCa hlavy pankreatu. Pobyt: JIP. Plán: Analgezie epidurálním katetrem, LMWH, preventivní dávka somatostatinu.',
    findings: [],
  },
  {
    id: 'doc_13',
    dateRaw: 'D-1 15:06:00',
    dayOffset: -1,
    dayLabel: 'Den -1',
    timeLabel: '15:06',
    docType: 'RIS.Nalez',
    docTitle: 'Radiologický nález',
    ward: 'Radiologie',
    content:
      'RTG plic vleže AP\n\nRTG hrudníku vleže. CVK zprava cestou VJI, konec v oblasti VCS. Bez PNO. Plicní parenchym bez infiltrace. Srdeční stín nerozšířen.\n\nZávěr: CVK v adekvátní poloze, bez PNO.\n\nMUDr.',
    findings: [],
  },
  {
    id: 'doc_10',
    dateRaw: 'D-2 12:10:00',
    dayOffset: -2,
    dayLabel: 'Den -2',
    timeLabel: '12:10',
    docType: 'AMB.Zaznam',
    docTitle: 'Ambulantní záznam',
    ward: 'Ambulance',
    content:
      'Počátek vyšetření: D-2 13:24\nPředoperační anesteziologické vyšetření před plánovanou pylorus šetřící pankreatoduodenektomie.\nOA: Gastroezofageální reflux\nFA: Controloc 20 mg 1-0-0\nAlergie: neguje\nVáha: 78 kg  Výška: 182 cm  BMI: 23,5\nLab.: KO v normě, koagulace v normě, bilirubin 15 µmol/l, kreatinin 66 µmol/l\nEKG: SR 70/min, BLRTW\nASA: 2   Mallampati: 2\nPlán: CA + epidurální katetr Th7-9, CVK, invazivní monitorace TK.\nPacient poučen, informovaný souhlas podepsán.\nPremedikace: chron. medikace, večer před výkonem LMWH, ráno bandáže DKK.',
    findings: [],
  },
  {
    id: 'doc_9',
    dateRaw: 'D-2 09:58:00',
    dayOffset: -2,
    dayLabel: 'Den -2',
    timeLabel: '09:58',
    docType: 'INP.PrijmaciZprava',
    docTitle: 'Příjmací zpráva',
    ward: 'Chirurgická klinika',
    content:
      'Váha: 78 kg   TK: 136/65 mmHg   Tep: 73/min   Teplota: 36,2 °C\nVýška: 182 cm   BMI: 23,5   Poč. dechů: 15 za min.\n\nPři vědomí, orientován, spolupracuje, kůže bez ikteru, bez cyanózy, eupnoický.\nHlava a krk: zornice izokorické, jazyk vlhký, štítná žláza nezvětšena, uzliny nehmatné.\nHrudník: dýchání sklípkové bilat. čisté, AS pravidelná, ozvy ohraničené.\nBřicho: v úrovni, prohmatné, bez rezistence, játra nezvětšena, peristaltika přítomna.\nDKK: bez otoků, bez známek TEN, pulzace hmatné.\n\nMUDr.',
    findings: [],
  },
  {
    id: 'doc_7',
    dateRaw: 'D-2 09:56:00',
    dayOffset: -2,
    dayLabel: 'Den -2',
    timeLabel: '09:56',
    docType: 'PAC.Anamneza',
    docTitle: 'Anamnéza',
    ward: 'Chirurgická klinika',
    content:
      'Základní anamnéza:\nRA: matka zemřela na ca prsu v 85 letech, otec zemřel na IM v 79 letech\nOA: adenoCa hlavy pankreatu po neoadjuvantní CHT (FOLFIRINOX)\n    Gastroezofageální reflux\nOperace: st.p. hysterektomii\nÚrazy: bez závažnějších\nFA: Controloc 20 mg 1-0-0\nAbusus: nekouří, alkohol příležitostně\nPSA: SD, dříve prodavačka, žije s manželkou\nFF: stolice světlejší, moč tmavá, úbytek 11 kg\nPL: MUDr.',
    findings: [],
  },
  {
    id: 'doc_6',
    dateRaw: 'D-2 09:55:00',
    dayOffset: -2,
    dayLabel: 'Den -2',
    timeLabel: '09:55',
    docType: 'PAC.Alergie',
    docTitle: 'Alergie',
    ward: 'Chirurgická klinika',
    content: 'neguje',
    findings: [],
  },
  {
    id: 'doc_5',
    dateRaw: 'D-2 09:11:00',
    dayOffset: -2,
    dayLabel: 'Den -2',
    timeLabel: '09:11',
    docType: 'AMB.Zaznam',
    docTitle: 'Ambulantní záznam',
    ward: 'Ambulance',
    content:
      'Počátek vyšetření: D-2 09:23\nPacient s adenoCa hlavy pankreatu přichází plánovaně k pylorus šetřící pankreatoduodenektomie.\nDle CT resekabilní nález.\nOA: Gastroezofageální reflux\nBez známek akutní infekce. Poukaz na bandáže vydán. Přijat na lůžkové oddělení.',
    findings: [],
  },
  {
    id: 'doc_3',
    dateRaw: 'D-17 14:45:00',
    dayOffset: -17,
    dayLabel: 'Den -17',
    timeLabel: '14:45',
    docType: 'AMB.Zaznam',
    docTitle: 'Ambulantní záznam',
    ward: 'Ambulance',
    content:
      'Zápis z multioborové komise D-17\nPacient 56 let, adenoCa hlavy pankreatu. Po 6 cyklech neoadjuvantní CHT, restaging CT bez progrese. \nCT: ložisko 45 mm, kontakt s VMS do 90°, resekabilní, bez ascitu.\nCA 19-9: 327 kU/l\nZávěr komise: indikována pylorus šetřící pankreatoduodenektomie, operabilita dle anesteziologa.\nPřítomni: chirurgie MUDr., onkologie MUDr., radiologie MUDr., gastroenterologie MUDr.',
    findings: [],
  },
];

const RAW_CASE_CHECKS: CaseLevelCheck[] = [
  {
    id: 'case_cross_1',
    trafficLight: 'yellow',
    tag: 'Mezidokumentová kontrola (Pass A vs. Pass B)',
    eventId: 'evt_abscess',
    eventLabel: 'Událost 1 · Absces v subhepatiu',
    title:
      'Rozměr kolekce se liší mezi Epikrízou Den +7 (4,9 cm) a CT nálezem Den +7 (64 × 22 mm); Pass B ověřuje, zda jde o jedinou kolekci.',
    links: [
      { docId: 'doc_22', label: 'Epikríza, Den +7' },
      { docId: 'doc_25', label: 'CT nález, Den +7' },
      { docId: 'doc_51', label: 'Závěrečná zpráva, Den +24' },
    ],
    options: [
      {
        label: 'Jde o stejnou kolekci (1 Complication Event, IIIa)',
        grade: 'IIIa',
        summary: 'Jediná subhepatální kolekce',
      },
      {
        label: 'Dvě nezávislé kolekce / události',
        grade: 'IIIa',
        separateEvent: true,
        summary: 'Druhá samostatná kolekce',
      },
    ],
    resolved: false,
  },
];

export function createMockCase(caseId = 'SYN-0004'): Case {
  const documents: ClinicalDocument[] = RAW_SYN_0004_RECORDS.map((raw) => ({
    docId: raw.id,
    dateRaw: raw.dateRaw,
    dayOffset: raw.dayOffset,
    dayLabel: raw.dayLabel,
    timeLabel: raw.timeLabel,
    docType: raw.docType,
    docTitle: raw.docTitle,
    ward: raw.ward,
    content: raw.content,
    findings: raw.findings.map((f) => ({
      id: f.id,
      trafficLight: f.trafficLight,
      tag: f.tag,
      eventId: f.eventId,
      eventLabel: f.eventLabel,
      title: f.title,
      footnote: f.footnote,
      relatedDocId: f.relatedDocId,
      relatedDocLabel: f.relatedDocLabel,
      evidenceSpans: f.phrases.map((phrase) => spanFromPhrase(raw.id, raw.content, phrase)),
      proposedGrade: f.proposedGrade,
      proposedSummary: f.proposedSummary,
      options: f.options?.map((o) => ({ ...o })),
      resolved: false,
    })),
  }));

  const caseChecks: CaseLevelCheck[] = RAW_CASE_CHECKS.map((c) => ({
    ...c,
    links: c.links.map((l) => ({ ...l })),
    options: c.options.map((o) => ({ ...o })),
  }));

  return {
    caseId: caseId || 'SYN-0004',
    sex: 'muž',
    age: 56,
    diagnosisCode: 'C250',
    primaryProcedure: 'Pylorus šetřící pankreatoduodenektomie, D+0',
    admitDay: -17,
    dischargeDay: 24,
    documents,
    caseChecks,
    assessment: {
      assessmentId: `${caseId || 'SYN-0004'}-qa-v1-preliminary`,
      caseId: caseId || 'SYN-0004',
      version: 1,
      status: 'preliminary',
      trafficLight: 'yellow',
      explanationCs: 'Nalezeny vyžadované klinické kontroly před podpisem.',
      grade: 'IIIa',
      candidateSet: ['IIIa', 'IIIb'],
      cci: 26.2,
      signedBy: null,
      originalAiDraftId: null,
      replacesAssessmentId: null,
    },
    source: 'mock',
    backendEventIds: ['evt_abscess', 'evt_transfusion'],
  };
}
