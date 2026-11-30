"""Stage 1: complete synthetic AP dataset for the fictional NordWerk GmbH.

Modules:
    config          GenerationConfig (sizes, seed, date range, planted-error rates)
    models          Pydantic models for all operational and ground-truth entities
    reference       static fictional reference data (names, cities, banks, items)
    identifiers     VAT-ID / IBAN / BIC generation
    communications  German/English correspondence templates
    generator       Stage1Generator (organisation -> process simulation -> records)
    quality         data quality report and ground-truth oracle
    export          CSV/Parquet writer, manifest, loader
    documents       sample invoice documents for Stage 5 development
    cli             command-line interface
"""
