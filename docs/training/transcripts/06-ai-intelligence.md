# AI Intelligence and Configuration

*Three answer modes, and never a fourth*  
Track: Foundry Operations

## Opening

The AI layer answers questions from collected knowledge. What matters most is what it refuses to do.

## 1. Three modes

Grounded means an answer written from retrieved passages with citations. Extractive means the source passages are quoted directly. No answer means the knowledge is not there. There is deliberately no fourth mode where a model fills the gap from memory.

On screen:

- grounded: synthesised, with citations
- extractive: quoted verbatim, with citations
- no_answer: the honest result when coverage is missing

> A no-answer is the system working correctly. Collect more rather than loosening the setting.

## 2. A real answer from this build

Asked when to sow rice in Tamil Nadu, the live system answered in extractive mode. It reported that no language model was reachable, quoted the closest passage it held, and cited the document, the repository and the page number. It did not invent a sowing date.

On screen:

- mode: extractive, generated: false
- Citation carried source name, URL and page number
- The passage retrieved was about chilli, not rice sowing

> Narrow coverage shows up as a weak match. That is visible and fixable. A fabricated date would be neither.

## 3. AI Configuration

This screen shows which providers are configured and how answers are assembled. Foundry runs with no paid provider: retrieval and extraction work locally, and cloud assistance is reported as unavailable rather than pretended.

On screen:

- cloud_ai_assistance: false in this deployment
- image_identification: false
- Retrieval and extractive answering work without any key
