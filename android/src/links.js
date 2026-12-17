// Official portals worth a farmer's time.
//
// These are hand-picked and fixed in the app rather than asked of the model,
// because a hallucinated government URL is worse than no link at all — it sends
// someone to a dead page or, worse, to somebody else's lookalike site. The model
// may still suggest links inside a guide, but this list is the one we vouch for.

export const LINKS = {
  farming: [
    {
      title: 'TNAU Agritech Portal',
      what: 'Crop-by-crop package of practices from Tamil Nadu Agricultural University',
      url: 'https://agritech.tnau.ac.in',
    },
    {
      title: 'ICAR',
      what: 'Indian Council of Agricultural Research — national research and advisories',
      url: 'https://icar.org.in',
    },
    {
      title: 'Find your nearest KVK',
      what: 'Krishi Vigyan Kendra — your local farm science centre, for free advice and soil testing',
      url: 'https://kvk.icar.gov.in',
    },
    {
      title: 'Soil Health Card',
      what: 'Apply for or check your soil test report',
      url: 'https://soilhealth.dac.gov.in',
    },
    {
      title: 'Agmarknet',
      what: 'Daily mandi prices for your crop, market by market',
      url: 'https://agmarknet.gov.in',
    },
    {
      title: 'eNAM',
      what: 'National Agriculture Market — sell online across mandis',
      url: 'https://enam.gov.in',
    },
  ],

  livestock: [
    {
      title: 'Dept. of Animal Husbandry & Dairying',
      what: 'Central schemes, disease alerts and programmes for livestock keepers',
      url: 'https://dahd.nic.in',
    },
    {
      title: 'NDDB',
      what: 'National Dairy Development Board — dairy practice, breeding and cooperatives',
      url: 'https://www.nddb.coop',
    },
    {
      title: 'TANUVAS',
      what: 'Tamil Nadu Veterinary and Animal Sciences University — breed and health guidance',
      url: 'https://www.tanuvas.ac.in',
    },
    {
      title: 'Find your nearest KVK',
      what: 'Local farm science centre — many run veterinary camps and training',
      url: 'https://kvk.icar.gov.in',
    },
    {
      title: 'ICAR',
      what: 'National research on breeds, feed and animal health',
      url: 'https://icar.org.in',
    },
  ],

  schemes: [
    {
      title: 'PM-KISAN',
      what: 'Income support for landholding farmers — check your status or register',
      url: 'https://pmkisan.gov.in',
    },
    {
      title: 'PMFBY',
      what: 'Pradhan Mantri Fasal Bima Yojana — crop insurance',
      url: 'https://pmfby.gov.in',
    },
    {
      title: 'myScheme',
      what: 'Government of India finder for every scheme you may be eligible for',
      url: 'https://www.myscheme.gov.in',
    },
    {
      title: 'Agriculture Infrastructure Fund',
      what: 'Loans for storage, cold rooms and post-harvest infrastructure',
      url: 'https://agriinfra.dac.gov.in',
    },
    {
      title: 'Dept. of Agriculture & Farmers Welfare',
      what: 'Central schemes, subsidies and programme notices',
      url: 'https://agriwelfare.gov.in',
    },
    {
      title: 'Dept. of Animal Husbandry & Dairying',
      what: 'Livestock schemes, dairy and poultry support',
      url: 'https://dahd.nic.in',
    },
  ],

  research: [
    {
      title: 'ICAR research publications',
      what: 'Papers, bulletins and package of practices from national institutes',
      url: 'https://icar.org.in',
    },
    {
      title: 'TNAU Agritech Portal',
      what: 'Practical technologies with trial data behind them',
      url: 'https://agritech.tnau.ac.in',
    },
    {
      title: 'KVK network',
      what: 'Your local centre runs on-farm trials and can test an idea with you',
      url: 'https://kvk.icar.gov.in',
    },
    {
      title: 'Krishi Vigyan portal',
      what: 'ICAR knowledge resources for extension and farm practice',
      url: 'https://krishi.icar.gov.in',
    },
  ],
};

// The number a farmer can actually ring. Shown next to the links because a phone
// call beats a web page when a crop is dying today.
export const HELPLINE = {
  title: 'Kisan Call Centre',
  number: '1800-180-1551',
  what: 'Free farm advice by phone in your own language, 6am to 10pm',
};
