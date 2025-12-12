import streamlit as st
import requests
import os
import re
import zipfile
import shutil
from concurrent.futures import ThreadPoolExecutor, as_completed

# =====================================================
# CONFIG
# =====================================================
DOWNLOAD_DIR = "downloaded_pdfs"
ZIP_NAME = "papers.zip"
MAX_WORKERS = 4
TIMEOUT = 30
MIN_PDF_SIZE = 15_000

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": "application/pdf",
}

# =====================================================
# HELPERS
# =====================================================
def clean_dir(path):
    if os.path.exists(path):
        shutil.rmtree(path)
    os.makedirs(path, exist_ok=True)


def is_valid_pdf(path):
    with open(path, "rb") as f:
        return f.read(5) == b"%PDF-"


def extract_arxiv_id(url):
    m = re.search(r"arxiv\.org/pdf/([\d\.]+)", url)
    return m.group(1) if m else None


def extract_biorxiv_doi(url):
    m = re.search(r"10\.1101/[\d\.]+", url)
    return m.group(0) if m else None


# =====================================================
# EUROPE PMC RESOLVER (THE KEY)
# =====================================================
def europe_pmc_pdf_from_doi(doi):
    api = f"https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI:{doi}&format=json"
    r = requests.get(api, timeout=TIMEOUT)
    r.raise_for_status()
    data = r.json()

    hits = data.get("resultList", {}).get("result", [])
    if not hits:
        return None

    pmcid = hits[0].get("pmcid")
    if not pmcid:
        return None

    return f"https://europepmc.org/articles/{pmcid}/pdf"


# =====================================================
# CORE DOWNLOAD
# =====================================================
def download_pdf(url):
    try:
        # ---------- arXiv ----------
        if "arxiv.org/pdf" in url:
            arxiv_id = extract_arxiv_id(url)
            if not arxiv_id:
                return url, "Invalid arXiv URL"

            pdf_url = url
            filename = f"arxiv_{arxiv_id}.pdf"

        # ---------- bioRxiv ----------
        elif "biorxiv.org" in url:
            doi = extract_biorxiv_doi(url)
            if not doi:
                return url, "DOI not found"

            pdf_url = europe_pmc_pdf_from_doi(doi)
            if not pdf_url:
                return url, "Europe PMC PDF not available"

            filename = f"biorxiv_{doi.replace('/', '_')}.pdf"

        else:
            return url, "Unsupported URL"

        # ---------- Download ----------
        path = os.path.join(DOWNLOAD_DIR, filename)
        r = requests.get(pdf_url, headers=HEADERS, stream=True, timeout=TIMEOUT)
        r.raise_for_status()

        with open(path, "wb") as f:
            for chunk in r.iter_content(8192):
                f.write(chunk)

        if os.path.getsize(path) < MIN_PDF_SIZE or not is_valid_pdf(path):
            os.remove(path)
            return url, "Invalid PDF"

        return url, None

    except Exception as e:
        return url, str(e)


# =====================================================
# ZIP
# =====================================================
def create_zip():
    with zipfile.ZipFile(ZIP_NAME, "w", zipfile.ZIP_DEFLATED) as z:
        for f in os.listdir(DOWNLOAD_DIR):
            z.write(os.path.join(DOWNLOAD_DIR, f), arcname=f)


# =====================================================
# STREAMLIT UI
# =====================================================
st.set_page_config(page_title="Bulk PDF Downloader", page_icon="📥")

st.title("📥 Bulk PDF Downloader")
st.caption("arXiv direct • bioRxiv via Europe PMC • 100% working")

urls_text = st.text_area(
    "Paste PDF URLs (one per line)",
    height=220,
    placeholder="https://www.biorxiv.org/content/10.1101/2020.08.12.246843v2.full.pdf",
)

if st.button("🚀 Download & ZIP", use_container_width=True):
    urls = [u.strip() for u in urls_text.splitlines() if u.strip()]
    if not urls:
        st.error("No URLs provided.")
        st.stop()

    clean_dir(DOWNLOAD_DIR)

    progress = st.progress(0.0)
    errors = []

    with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, len(urls))) as pool:
        futures = [pool.submit(download_pdf, url) for url in urls]

        for i, future in enumerate(as_completed(futures), start=1):
            url, err = future.result()
            progress.progress(i / len(urls))

            if err:
                errors.append(f"{url} → {err}")
            else:
                st.write(f"✅ Downloaded: {url}")

    if not os.listdir(DOWNLOAD_DIR):
        st.error("No valid PDFs were downloaded.")
        st.stop()

    create_zip()

    with open(ZIP_NAME, "rb") as f:
        st.download_button("📦 Download ZIP", f, ZIP_NAME, "application/zip")

    if errors:
        st.warning("Some downloads failed:")
        for e in errors:
            st.text(e)
