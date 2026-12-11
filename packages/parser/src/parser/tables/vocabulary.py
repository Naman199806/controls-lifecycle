"""Header words people use for stop logs, work orders and production counts, in several languages (brief 145).

Each *concept* (start, end, duration, machine, fault_code, ...) lists header keys with their language. Keys
are compared as ``fold_header``: accents dropped, lower case, letters and digits only, so "Código de falla",
"CODIGO_DE_FALLA" and "codigo de falla:" are the same header. ``rules.table_mapping`` decides which concept
becomes which field of a target; this module only knows words. Fixed lists; no guessing.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional, Sequence

#: header words too general to place a header by its start ("Production" is not a product).
NO_PREFIX = frozenset({"product", "produkt", "producto", "produit", "article", "artikel", "location"})

LANGUAGES = {"en": "English", "es": "Spanish", "de": "German", "fr": "French", "pt": "Portuguese"}


def fold_header(text: str) -> str:
    """"Fecha de Início:" -> "fechadeinicio"; "Maßnahme" -> "massnahme"."""
    t = str(text or "").replace("ß", "ss").replace("ẞ", "ss")
    t = unicodedata.normalize("NFKD", t)
    t = "".join(c for c in t if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _w(**langs: str) -> tuple[tuple[str, str], ...]:
    out: list[tuple[str, str]] = []
    for lang, words in langs.items():
        out.extend((w, lang) for w in words.split())
    return tuple(out)


#: concept -> ((key, language), ...), most specific first. A key appears under one concept only.
CONCEPTS: dict[str, tuple[tuple[str, str], ...]] = {
    "start": _w(
        en="start starttime startdate startdatetime startedat stopstart stopbegin downtimestart eventstart "
           "begin begintime from timedown downat stoppedat shiftstart periodstart intervalstart",
        es="inicio fechainicio horainicio fechahorainicio fechadeinicio horadeinicio iniciodeparo inicioparo "
           "inicioparada comienzo desde",
        de="beginn startzeit beginnzeit stillstandbeginn stoerungbeginn storungbeginn von",
        fr="debut heuredebut datedebut debutarret",
        pt="datainicio iniciodaparada"),
    "end": _w(
        en="end endtime enddate enddatetime endedat stopend downtimeend eventend finish finishtime to restart "
           "restarted backup backupat uptime resumed shiftend periodend intervalend",
        es="fin fechafin horafin fechadefin horadefin finparo finparada final hasta termino reinicio arranque",
        de="ende endzeit stillstandende stoerungende storungende bis wiederanlauf",
        fr="heurefin datefin finarret reprise",
        pt="fim datafim horafim fimdaparada retorno"),
    "duration": _w(
        en="duration durationmin durationmins durationminutes durationsec durationsecs durationseconds "
           "durationhours durationhrs durationh downtime downtimemin downtimemins downtimeminutes downtimehrs "
           "downtimehours downtimesec minutes mins minutesdown hoursdown stoptime stopduration losttime "
           "lostminutes dt totaldowntime",
        es="duracion duracionmin duracionminutos duracionhoras minutos tiempoparado tiempomuerto tiempodeparo "
           "tiempoperdido horasparo",
        de="dauer stillstandsdauer stillstanddauer stillstandszeit ausfallzeit minuten",
        fr="duree dureearret tempsarret tempsdarret",
        pt="duracao tempoparado tempodeparada"),
    "date": _w(
        en="date day shiftdate productiondate stopdate eventdate",
        es="fecha dia fechaturno",
        de="datum tag",
        fr="jour",
        pt="data"),
    "machine": _w(
        en="machine machinename machineid equipment equipmentname equipmentid equip asset assetname assetid "
           "assetnum assetnumber workcenter workcentre station resource unit stoplocation location downtimelocation",
        es="maquina nombredemaquina equipo activo estacion centrodetrabajo",
        de="maschine anlage anlagenteil betriebsmittel arbeitsplatz",
        fr="equipement",
        pt="equipamento ativo"),
    "line": _w(
        en="line linename productionline area cell",
        es="linea",
        de="linie",
        fr="ligne",
        pt="linha"),
    "fault_code": _w(
        en="faultcode fault errorcode error alarmcode alarm alarmno stopcode downtimecode reasoncode losscode "
           "failurecode causecode problemcode code",
        es="codigo codigodefalla codigofalla codigodeparo codigoparo codigodeerror codigoerror codigoalarma",
        de="fehlercode stoerungscode storungscode fehlernummer",
        fr="codedefaut codeerreur codearret",
        pt="codigodefalha codigofalha"),
    "reason": _w(
        en="reason reasontext stopreason downtimereason stop cause description desc problem issue failure event "
           "eventdescription problemdescription symptom",
        es="motivo motivodeparo motivoparada causa razon descripcion problema falla",
        de="grund ursache beschreibung stoerung storung stoerungsgrund",
        fr="motif raison probleme",
        pt="descricao problema"),
    "action": _w(
        en="action actiontaken correctiveaction fix resolution remedy solution whatwasdone repair workdone",
        es="accion acciontomada accioncorrectiva solucion reparacion",
        de="massnahme behebung losung",
        fr="actioncorrective reparation",
        pt="acao acaotomada solucao"),
    "shift": _w(
        en="shift shiftname shiftcode shiftid crew team",
        es="turno",
        de="schicht",
        fr="equipe"),
    "planned": _w(
        en="planned plannedunplanned isplanned stoptype downtimetype",
        es="planificado programado tipodeparo tipoparo",
        de="geplant",
        fr="planifie",
        pt="planejado"),
    # Brief 163: a reason category ("Stop group" in Evocon-style exports) and the product running. Stop logs keep
    # both as notes; neither is a fault code (a product code column once read as one by its value shape).
    "reason_group": _w(
        en="stopgroup reasongroup reasoncategory stopcategory downtimegroup downtimecategory lossgroup "
           "losscategory",
        es="grupodeparo grupoparo categoriadeparo",
        de="stoerungsgruppe storungsgruppe stillstandsgruppe",
        fr="groupearret"),
    "product": _w(
        en="productcode product productid productno productnumber productname sku article articlecode "
           "articleno",
        es="producto codigodeproducto codigoproducto",
        de="produkt artikel artikelnummer",
        fr="produit codeproduit",
        pt="codigodoproduto"),
    "notes": _w(
        en="notes note comments comment remarks observations memo extratext additionaltext additionalinfo",
        es="observaciones notas comentarios",
        de="bemerkung bemerkungen kommentar notiz",
        fr="remarques commentaire commentaires",
        pt="observacoes comentarios"),
    "external_id": _w(
        en="wonum wo wono wonumber workorder workorderno workordernumber workorderid order orderno ticket "
           "ticketno jobno",
        es="ot numerodeot ordendetrabajo folio",
        de="auftrag auftragsnummer auftragsnr",
        fr="ordre numerodordre",
        pt="ordemdeservico"),
    "opened": _w(
        en="reportdate datereported reported reportedon opened openedon dateopened created createdon "
           "datecreated requestdate malfunctionstart breakdownstart",
        es="fechadereporte fechaapertura creada fechadecreacion",
        de="gemeldet erstellt meldedatum",
        fr="datecreation ouvert",
        pt="abertura dataabertura"),
    "closed": _w(
        en="actfinish closed closedon dateclosed completed completedon datecompleted finished actualfinish "
           "malfunctionend",
        es="cerrada fechadecierre cierre terminada",
        de="abgeschlossen erledigt",
        fr="cloture termine",
        pt="fechamento concluida"),
    "wo_type": _w(
        en="worktype type wotype ordertype maintenancetype jobtype category class",
        es="tipo tipodeorden tipodetrabajo",
        de="auftragsart typ",
        pt="tipodeordem"),
    "part": _w(
        en="itemnum item part parts partno partnumber partused partsused material sparepart catalognumber "
           "catno",
        es="refaccion repuesto parte numerodeparte",
        de="ersatzteil teilenummer",
        fr="piece reference",
        pt="peca"),
    "good": _w(
        en="good goodcount goodparts goodunits goodqty goodquantity yield ok okparts accepted",
        es="buenas piezasbuenas buenos conformes cantidadbuena",
        de="gutteile gut gutmenge",
        fr="bonnes piecesbonnes",
        pt="boas pecasboas"),
    "bad": _w(
        en="scrap scrapcount scrapqty reject rejects rejectcount rejectqty bad badcount badparts defects nok "
           "nokparts waste",
        es="malas piezasmalas rechazos rechazo desperdicio merma noconformes",
        de="ausschuss schlechtteile nio",
        fr="rebuts rebut mauvaises",
        pt="refugo rejeitos pecasruins"),
    "total": _w(
        en="total totalcount totalparts produced output count quantity qty",
        es="producidas produccion cantidad",
        de="menge gesamtmenge produziert",
        fr="quantite",
        pt="quantidade produzidas"),
    "ideal_cycle": _w(
        en="idealcycletime idealcycletimes idealcycleseconds idealcycletimesec idealcycle idealct "
           "standardcycletime cycletime",
        es="tiempodeciclo cicloideal",
        de="taktzeit zykluszeit",
        fr="tempsdecycle",
        pt="tempodeciclo"),
    "ideal_rate": _w(
        en="ratedspeed ratedspeedperhour idealrate idealrateperhour unitsperhour uph",
        es="velocidadnominal piezasporhora",
        de="nenngeschwindigkeit stueckprostunde"),
}

_EXACT: dict[str, tuple[str, str]] = {}
for _concept, _words in CONCEPTS.items():
    for _key, _lang in _words:
        _EXACT.setdefault(_key, (_concept, _lang))


def concept_of(header: str) -> Optional[tuple[str, str, str]]:
    """(concept, language, how) for a header, or None. ``how`` is ``exact`` (the whole header is a known
    word) or ``starts`` (it starts with a known word of 5+ letters: "Downtime (hrs)", "Descripción larga")."""
    key = fold_header(header)
    if not key:
        return None
    if key in _EXACT:
        c, lang = _EXACT[key]
        return c, lang, "exact"
    best: Optional[tuple[str, str, str]] = None
    best_len = 0
    for w, (c, lang) in _EXACT.items():
        if len(w) >= 5 and w not in NO_PREFIX and key.startswith(w) and len(w) > best_len:
            best, best_len = (c, lang, "starts"), len(w)
    return best


def header_hits(cells: Sequence[str]) -> int:
    """How many distinct cells of a candidate header row are known header words (header row detection). A value
    repeated across a merged group cell ("Stop" over Start and End) counts once."""
    return sum(1 for k in {fold_header(c) for c in cells if c} if k and concept_of(k) is not None)


__all__ = ["CONCEPTS", "LANGUAGES", "concept_of", "fold_header", "header_hits"]
