# Funkcje pomocnicze projektu. Import w notebookach: import utils.tools as tools
import pandas as pd
import numpy as np
import hashlib
import re
import pyarrow.parquet as pq
# Suma kontrolna (hash) danych w pliku Parquet, z uwzględnieniem sortowania po kolumnach TowId i Data.
def hash_danych_bezpieczny(sciezka_parquet, kolumny_sortowania=['TowId', 'Data']):
    df = pd.read_parquet(sciezka_parquet)
    df = df.sort_values(kolumny_sortowania).reset_index(drop=True)
    return hashlib.sha256(
        pd.util.hash_pandas_object(df, index=False).values.tobytes()
    ).hexdigest()


# Nazwa dnia tygodnia z DzienTygodnia (1 = pn … 7 = nd) — do wykresów i tabel w EDA.
# Kolumna NazwaDnia nie jest trzymana w fact_inka_final (redundancja z DzienTygodnia).
# Zwraca kategorię uporządkowaną pn → nd, niezależną od ustawień językowych systemu.
# Użycie: df['NazwaDnia'] = tools.nazwa_dnia(df['DzienTygodnia'])
NAZWY_DNI = {1: 'Poniedziałek', 2: 'Wtorek', 3: 'Środa', 4: 'Czwartek',
             5: 'Piątek', 6: 'Sobota', 7: 'Niedziela'}

def nazwa_dnia(dzien_tygodnia):
    return pd.Categorical(dzien_tygodnia.map(NAZWY_DNI),
                          categories=list(NAZWY_DNI.values()), ordered=True)


# Rok i miesiąc 'YYYY-MM' z kolumny Data — do wykresów i tabel w EDA.
# Kolumna RokMiesiac nie jest trzymana w fact_inka_final (redundancja z Data / Rok + Miesiac).
# Do samego grupowania miesięcznego wystarczy: df.groupby(df['Data'].dt.to_period('M')).
# Użycie: df['RokMiesiac'] = tools.rok_miesiac(df['Data'])
def rok_miesiac(data):
    return data.dt.strftime('%Y-%m')


# ---------------------------------------------------------------------------
# A2. Wejście (EDA_specyfikacja.md, A2)
# ---------------------------------------------------------------------------

# Plik wejściowy EDA (E1–E6) i stany (E7–E8).
SCIEZKA_FACT = 'dane/interim/fact_inka_final.parquet'
SCIEZKA_FACT_STANY = 'dane/interim/fact_inka_final_stany.parquet'

# Ziarno tabeli: pozycja dokumentu. Kolumny sortowania do hasha wejściowego.
KOLUMNY_SORTOWANIA_FACT = ['SKU', 'Data', 'DokId', 'Kolejnosc']

# Typ dokumentu sprzedaży. Tylko te wiersze wchodzą do popytu.
TYP_DOK_SPRZEDAZ = 21

# Kolumny używane w EDA (A2). Wczytujemy tylko je, nie cały plik (60 kolumn).
KOLUMNY_EDA = [
    'SKU', 'Data', 'DokId', 'TypDok', 'IloscPlus', 'Wartosc', 'AsId',
    'NazwaAsort', 'CzyWazony', 'DzienTygodnia', 'TydzienRokuISO', 'RokISO',
    'Rok', 'Miesiac', 'DzienMiesiaca', 'CzyZamkniety', 'CzySwieto',
    'CzyDlugiWeekend', 'CzyNiedzielaHandlowa', 'CzyRoboczy', 'DniDoSwieta',
    'DniPoSwiecie', 'OknoSwiateczne', 'CzyPromocja', 'TypPromocji', 'ObnizkaPct',
]


def hash_wejscia(sciezka_parquet, kolumny_sortowania=KOLUMNY_SORTOWANIA_FACT):
    """Krok 1 A2: hash wejściowy (wrapper na hash_danych_bezpieczny z sortowaniem fact)."""
    return hash_danych_bezpieczny(sciezka_parquet, kolumny_sortowania=kolumny_sortowania)


def _zdejmij_kategorie_liczbowe(df):
    """Kolumny Categorical bez porządku nie przechodzą przez min / max / agg (TypeError).

    - kategorie liczbowe (0/1) -> zwykły typ liczbowy,
    - kategorie tekstowe z liczbami ('0', '1') -> liczby,
    - 'True' / 'False' -> 1 / 0,
    - inne kategorie tekstowe -> Categorical z porządkiem (as_ordered), żeby max / min działały.
    """
    for c in df.columns:
        if not isinstance(df[c].dtype, pd.CategoricalDtype):
            continue
        kat = df[c].cat.categories
        if pd.api.types.is_numeric_dtype(kat):
            docelowy = float if df[c].isna().any() else kat.dtype
            df[c] = df[c].astype(docelowy)
            continue
        tekst = set(map(str, kat))
        if tekst <= {'True', 'False'}:
            mapa = {k: (1 if str(k) == 'True' else 0) for k in kat}
        else:
            liczby = pd.to_numeric(pd.Series(list(kat), dtype=object), errors='coerce')
            if liczby.notna().all():
                mapa = dict(zip(kat, liczby))
            else:
                df[c] = df[c].cat.as_ordered()
                continue
        wynik = df[c].astype(object).map(mapa)
        df[c] = wynik.astype(float) if wynik.isna().any() else wynik.astype(
            int if all(float(v).is_integer() for v in mapa.values()) else float)
    return df


def wczytaj_wejscie(sciezka_parquet, kolumny=KOLUMNY_EDA, typ_dok=TYP_DOK_SPRZEDAZ):
    """Kroki 2–3 A2: wczytanie tylko potrzebnych kolumn i filtr TypDok == 21.

    Zwraca DataFrame z wierszami TypDok == 21. Wiersze zerowe z kroku calendar
    (DokId = -1, IloscPlus = 0) zostają: to dni zerowe i wchodzą do popytu jako 0.
    Asserty sprawdzają obecność kolumn i zakresy flag (A6) zamiast zakładać.
    """
    kolumny = list(kolumny)
    dostepne = set(pq.ParquetFile(sciezka_parquet).schema_arrow.names)
    brak = set(kolumny) - dostepne
    assert not brak, f'Brak kolumn w pliku: {sorted(brak)}'

    df = pd.read_parquet(sciezka_parquet, columns=kolumny)
    df = _zdejmij_kategorie_liczbowe(df)

    df = df[df['TypDok'] == typ_dok].reset_index(drop=True)

    for flaga in ['CzyZamkniety', 'CzyWazony']:
        wartosci = set(df[flaga].dropna().unique())
        assert wartosci <= {0, 1}, f'{flaga} ma wartości poza {{0, 1}}: {wartosci}'

    return df


def suma_popytu_kontrolna(df, kolumna='IloscPlus'):
    """Krok 5 A2: suma IloscPlus przed agregacją (dla TypDok == 21).

    Użycie:
        df = tools.wczytaj_wejscie(SCIEZKA_FACT)
        suma_przed = tools.suma_popytu_kontrolna(df)
        agg = df.groupby(['SKU', 'Data'])['IloscPlus'].sum()
        tools.kontrola_sumy(agg, suma_przed)
    """
    return df[kolumna].sum()


def kontrola_sumy(wynik_agregacji, suma_przed, kolumna=None, rtol=1e-9, atol=1e-6):
    """Krok 5 A2: porównuje sumę po agregacji z sumą przed nią.

    wynik_agregacji może być Series (wynik groupby) lub DataFrame z kolumną `kolumna`.
    Tolerancja względna: IloscPlus bywa float (kg, CzyWazony = 1), a suma po
    agregacji zmienia kolejność dodawania, więc różnica rzędu 1e-9 * suma to szum,
    nie błąd. Rzuca AssertionError przy prawdziwej niezgodności (B8, cichy błąd).
    """
    if isinstance(wynik_agregacji, pd.DataFrame):
        suma_po = wynik_agregacji[kolumna].sum()
    else:
        suma_po = wynik_agregacji.sum()
    suma_po, suma_przed = float(suma_po), float(suma_przed)
    assert np.isclose(suma_po, suma_przed, rtol=rtol, atol=atol), (
        f'Kontrola sumy niezgodna: po agregacji {suma_po!r}, przed {suma_przed!r}'
    )
    return True


# ---------------------------------------------------------------------------
# A3. Definicje wspólne (EDA_specyfikacja.md, A3)
# Jedna definicja popytu dla wszystkich analiz - żadna nie liczy popytu po swojemu.
# ---------------------------------------------------------------------------

# AsId 319 ***PRZECENY: odpad towarowy sprzedawany taniej, nie jest popytem na towar.
ASID_PRZECENY = 319

# Okres analiz wzorców sprzedaży (EDA). 2025 to rok testowy - nie oglądamy go przed oceną.
LATA_EDA = (2023, 2024)
ROK_TESTOWY = 2025

# Dni życia SKU: wiersze istnieją od pierwszej sprzedaży do ostatniej + 14 dni.
DNI_PO_OSTATNIEJ_SPRZEDAZY = 14


def popyt_dzienny(df, klucze=('SKU', 'Data')):
    """Popyt dzienny = Σ IloscPlus dla TypDok == 21, bez ASID_PRZECENY.

    Dni zerowe z kroku calendar (IloscPlus = 0) dają 0 - zostają w wyniku.
    Zwraca DataFrame z kluczami `klucze` i kolumną IloscPlus (suma).
    Flagi nie są sumowane: dodajemy je do klucza, jeśli są potrzebne (A3).
    """
    d = df[df['TypDok'] == TYP_DOK_SPRZEDAZ]
    d = d[d['AsId'] != ASID_PRZECENY]
    return d.groupby(list(klucze), as_index=False)['IloscPlus'].sum()


def dni_otwarte(df):
    """Dzień otwarty: CzyZamkniety == 0. Średnie popytu liczymy tylko z tych dni."""
    assert set(df['CzyZamkniety'].dropna().unique()) <= {0, 1}, 'CzyZamkniety poza {0, 1}'
    return df[df['CzyZamkniety'] == 0]


def agreguj_addytywnie(df, klucze):
    """Agregat ponad SKU (grupa, sklep) z rozdziałem jednostek.

    Dodaje CzyWazony do kluczy: sztuki (0) i kg (1) nie są mieszane.
    Sumuje tylko IloscPlus i Wartosc. Cena = Wartosc / IloscPlus (ważona),
    nie first() i nie średnia arytmetyczna cen.
    """
    klucze = list(klucze) + ['CzyWazony']
    wynik = df.groupby(klucze, as_index=False)[['IloscPlus', 'Wartosc']].sum()
    wynik['CenaDnia'] = wynik['Wartosc'] / wynik['IloscPlus'].where(wynik['IloscPlus'] != 0)
    return wynik


def okno_zycia_sku(df):
    """Kolumna bool: czy wiersz leży w oknie życia SKU.

    Okno = od pierwszej sprzedaży (IloscPlus > 0) do ostatniej + 14 dni.
    Brak wiersza poza oknem NIE oznacza popytu zero - dlatego poza oknem
    dzień nie wchodzi do średnich jako 0.
    """
    sprzedaz = df[(df['TypDok'] == TYP_DOK_SPRZEDAZ) & (df['IloscPlus'] > 0)]
    zakres = sprzedaz.groupby('SKU')['Data'].agg(['min', 'max'])
    zakres['koniec'] = zakres['max'] + pd.Timedelta(days=DNI_PO_OSTATNIEJ_SPRZEDAZY)
    poczatek = df['SKU'].map(zakres['min'])
    koniec = df['SKU'].map(zakres['koniec'])
    return (df['Data'] >= poczatek) & (df['Data'] <= koniec)


def filtr_okres_eda(df, lata=LATA_EDA):
    """Zostawia tylko lata EDA wzorców (2023–2024). Rok testowy 2025 jest odrzucany.

    Nie stosować do E5 (zamówienia) i kontroli jakości danych na wszystkich latach.
    """
    assert ROK_TESTOWY not in lata, 'Rok testowy nie może być w zakresie EDA'
    return df[df['Data'].dt.year.isin(lata)]