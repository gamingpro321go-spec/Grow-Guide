# Documents, Extraction and OCR

*Turning files into readable text*  
Track: Foundry Operations

## Opening

Documents is where collected material becomes text the rest of the system can work on.

## 1. Registration before retrieval

Registering a document records that a URL exists. Nothing is downloaded at this point. On a source without extraction permission every row is created as permission blocked, which is the honest picture: we know what is there and we may not read it.

On screen:

- discovered: known, not yet fetched
- permission_blocked: known, not permitted
- queued, extracting, extracted
- extraction_failed with the real reason

## 2. The permission gate runs first

When you ingest a document, the permission check happens before the payload is parsed. A refused document never has its bytes examined at all.

On screen:

- Gate first, then parse
- The permission status at extraction time is stored on the record
- Provenance survives even if the source's status changes later

> This ordering is deliberate. It means a refusal is provable after the fact.

## 3. PDF extraction and OCR

PDFs are read with pypdf. A PDF with no extractable text layer is flagged as scanned and routed to OCR rather than silently producing an empty document.

On screen:

- Text PDFs: parsed directly into sections
- Scanned PDFs: flagged is_scanned and needs_ocr
- Sections carry page numbers, which citations later use

> In this build, extracted documents produced over 1,700 sections with page-level provenance.

## 4. Automatic classification

Extracted documents are categorised by subject. In this build the categories produced included crop cultivation, soil and nutrients, irrigation, crop protection, seeds and varieties, plant diseases and livestock.

On screen:

- Categories are assigned from content, not from the filename
- Language is detected and recorded
- A document can hold several categories at once
