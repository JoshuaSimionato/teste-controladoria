import os
import re  #limpa documento
from glob import glob
from pathlib import Path
import pandas as pd


# ========================= NORMALIZAÇÕES =========================

def normalize_date(value):
    if pd.isna(value):
        return None
    dt = pd.to_datetime(value, dayfirst=True, errors="coerce")
    if pd.isna(dt):
        return None
    return dt.strftime("%Y-%m-%d")


def normalize_side(value):
    if pd.isna(value):
        return None

    text = str(value).strip().lower()

    if text in ["buy", "b", "compra"]:
        return "BUY"
    if text in ["sell", "s", "venda"]:
        return "SELL"

    return None


def normalize_document(value):
    if pd.isna(value):
        return None, None, None

    clean = re.sub(r"\D", "", str(value))

    if len(clean) == 11:
        formatted = f"{clean[:3]}.{clean[3:6]}.{clean[6:9]}-{clean[9:]}"
        return formatted, clean, "CPF"

    if len(clean) == 14:
        formatted = f"{clean[:2]}.{clean[2:5]}.{clean[5:8]}/{clean[8:12]}-{clean[12:]}"
        return formatted, clean, "CNPJ"

    return None, None, None


def normalize_number(value):
    if pd.isna(value):
        return None

    text = str(value).strip()

    if text == "":
        return None

    text = text.replace("R$", "").replace(" ", "")

    if "," in text and "." in text:
        if text.rfind(",") > text.rfind("."):
            text = text.replace(".", "").replace(",", ".")
        else:
            text = text.replace(",", "")
    elif "," in text:
        text = text.replace(",", ".")

    try:
        return float(text)
    except:
        return None


# =========================
# LEITURA DOS CSVs
# =========================

def read_files(base_path):
    # Do enunciado - Ler e consolidar os arquivos CSVs de data/transactions/
    files = sorted(glob(str(base_path / "data" / "transactions" / "*.csv")))

    dfs = []

    for file in files:
        df = pd.read_csv(file, sep=None, engine="python")
        df["source_file"] = os.path.basename(file)
        df["file_batch"] = re.search(r"(\d+)", os.path.basename(file)).group(1)
        dfs.append(df)

    return pd.concat(dfs, ignore_index=True)


# =========================
# LIMPEZA E VALIDAÇÃO
# =========================

def clean_and_validate(df):
    df = df.copy()

    df["date"] = df["date"].apply(normalize_date)
    df["side"] = df["side"].apply(normalize_side)

    docs = df["client_document"].apply(normalize_document)
    df[["client_document", "document_clean", "document_type"]] = pd.DataFrame(docs.tolist(), index=df.index)

    for col in ["quantity", "broker_fee", "tax"]:
        df[col] = df[col].apply(normalize_number)

    df["invalid_reason"] = None

    df.loc[df["date"].isna(), "invalid_reason"] = "invalid_date"
    df.loc[df["side"].isna() & df["invalid_reason"].isna(), "invalid_reason"] = "invalid_side"
    df.loc[df["document_clean"].isna() & df["invalid_reason"].isna(), "invalid_reason"] = "invalid_document"

    for col in ["quantity", "broker_fee", "tax"]:
        df.loc[df[col].isna() & df["invalid_reason"].isna(), "invalid_reason"] = "invalid_number"

    df.loc[(df["quantity"] <= 0) & df["invalid_reason"].isna(), "invalid_reason"] = "invalid_quantity"
    df.loc[((df["broker_fee"] < 0) | (df["tax"] < 0)) & df["invalid_reason"].isna(), "invalid_reason"] = "invalid_costs"

    valid = df[df["invalid_reason"].isna()].copy()
    invalid = df[~df["invalid_reason"].isna()].copy()

    return valid, invalid


# =========================
# DEDUPLICAÇÃO
# =========================

def deduplicate(df):
    df = df.sort_values(["trade_id", "file_batch"])
    return df.drop_duplicates("trade_id", keep="last")


# =========================
# ENRIQUECER COM PREÇOS
# =========================

def enrich_prices(df, base_path):
    prices = pd.read_excel(base_path / "data" / "prices.xlsx")

    prices["date"] = prices["date"].apply(normalize_date)
    prices["price"] = prices["price"].apply(normalize_number)

    return df.merge(prices, on=["date", "ticker"], how="left")


# =========================
# VALIDAR PREÇO
# =========================

def validate_price(df):
    invalid = df[df["price"].isna() | (df["price"] < 0)].copy()
    invalid["invalid_reason"] = "invalid_price"

    valid = df[~(df["price"].isna() | (df["price"] < 0))].copy()

    return valid, invalid


# =========================
# CÁLCULOS
# =========================

def calculate(df):
    df["gross_amount"] = df["quantity"] * df["price"]
    df.loc[df["side"] == "SELL", "gross_amount"] *= -1

    df["total_costs"] = df["broker_fee"] + df["tax"]
    df["net_amount"] = df["gross_amount"] - df["total_costs"]

    df["gross_amount"] = df["gross_amount"].round(2)
    df["total_costs"] = df["total_costs"].round(2)
    df["net_amount"] = df["net_amount"].round(2)

    return df


# =========================
# DAILY POSITIONS
# =========================

def format_brl(x):
    text = f"{x:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"R$ {text}"


def generate_daily(df, out_path):
    grouped = df.groupby(["date", "ticker"]).apply(
        lambda g: pd.Series({
            "gross_amount": g["gross_amount"].sum(),
            "total_costs": g["total_costs"].sum(),
            "avg_trade_price": (g["price"] * g["quantity"]).sum() / g["quantity"].sum()
        })
    ).reset_index()

    grouped["date"] = pd.to_datetime(grouped["date"]).dt.strftime("%d/%m/%Y")

    grouped["gross_amount"] = grouped["gross_amount"].apply(format_brl)
    grouped["total_costs"] = grouped["total_costs"].apply(format_brl)
    grouped["avg_trade_price"] = grouped["avg_trade_price"].apply(format_brl)

    grouped = grouped[["date", "ticker", "gross_amount", "avg_trade_price", "total_costs"]]

    grouped.to_excel(out_path / "daily_positions.xlsx", index=False)

# =========================
# ORDEM PEDIDA 
# =========================
def reorder_columns(df):
    cols = [
        "trade_id",
        "account_id",
        "client_document",
        "document_clean",
        "document_type",
        "date",
        "ticker",
        "side",
        "quantity",
        "price",
        "broker_fee",
        "tax",
        "gross_amount",
        "total_costs",
        "net_amount",
        "currency",
        "source_file",
    ]
    return df[cols]

# =========================
# MAIN
# =========================

def main():
    # Do enunciado - O programa deve ler os dados em data/ e gravar os resultados em out/ (criando a pasta se necessário).
    base_path = Path(__file__).resolve().parent
    out_path = base_path / "out"
    out_path.mkdir(exist_ok=True)

    df = read_files(base_path)

    valid, invalid = clean_and_validate(df)

    valid = deduplicate(valid)

    valid = enrich_prices(valid, base_path)

    valid, invalid_price = validate_price(valid)

    invalid = pd.concat([invalid, invalid_price])

    valid = calculate(valid)

    valid["document_clean"] = "'" + valid["document_clean"].astype(str).str.strip()
    invalid["document_clean"] = "'" + invalid["document_clean"].astype(str).str.strip()

    valid = reorder_columns(valid)

    original_cols = [
        "trade_id",
        "account_id",
        "client_document",
        "date",
        "ticker",
        "side",
        "quantity",
        "broker_fee",
        "tax",
        "currency",
    ]

    invalid = invalid[original_cols + ["invalid_reason", "source_file"]]

    valid.to_csv(out_path / "clean_transactions.csv", index=False)
    invalid.to_csv(out_path / "invalid_rows.csv", index=False)

    generate_daily(valid, out_path)

    print("✅ Processamento finalizado!")


if __name__ == "__main__":
    main()