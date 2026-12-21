# Data Sources and Permissions

*The gate everything else depends on*  
Track: Foundry Operations

## Opening

Data Sources is where you record where knowledge comes from and exactly what you may do with it. Get this wrong and everything downstream is unusable.

## 1. A source is a rights record, not a bookmark

Registering a source is not saving a link. You are recording who owns the material and what they permit. Nothing can be collected from a source until that permission exists with a legal basis behind it.

On screen:

- Publisher, organisation, region and languages
- Licence name and the exact licence URL
- Attribution text that must travel with the content
- A permission status that the system enforces

> A public website is not automatically a reusable data source.

## 2. The five permissions

Each source carries five separate rights: discover metadata, extract content, derivative use, redistribute, and download images. Holding one grants nothing about the others. A site may let you read and quote it while forbidding you to republish it or take its photographs.

On screen:

- discover_metadata: note that a page exists
- extract_content: read the text and pull claims
- derivative_use: translate or restructure it
- redistribute: send it to farmers
- download_images: keep its photographs

> Images are always separate. A CC BY paper often embeds third-party figures that are not covered.

## 3. Three statuses you will actually use

Approved means a verified licence allows the intended use. Restricted means some uses are allowed and others are not. Pending means the terms are unclear. An unknown licence is never approval.

On screen:

- APPROVED: verified licence covers the intended action
- RESTRICTED: partially permitted, bounded by scope notes
- PENDING: unclear, so nothing is authorised

> Record the evidence URL. A permission with no evidence is an opinion.

## 4. Worked example: CGSpace

CGSpace is a CGIAR research repository with mixed licensing. Items were checked one by one through its API. Of the items surveyed, one hundred and forty five were Creative Commons Attribution, which permits commercial reuse. Three hundred and forty had no licence at all, one hundred and thirty nine were all rights reserved, and forty eight were non-commercial. Only the attribution-licensed ones were collected.

On screen:

- Licence read per item, not assumed from the repository
- Share-alike excluded: it obliges your adaptation to carry the same licence
- Non-commercial excluded: this deployment is commercial
- Image permission deliberately left off

> Verification per document is the difference between a defensible knowledge base and a liability.
