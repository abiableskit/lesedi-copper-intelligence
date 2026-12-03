.PHONY: install run test dashboard notebooks docs clean

install:   ; pip install -r requirements-dev.txt
run:       ; python -m pipeline.run all
test:      ; pytest -v
dashboard: ; streamlit run dashboard/app.py
notebooks: ; python -m analytics.build_notebooks
docs:      ; cd warehouse && LESEDI_WAREHOUSE=../data/warehouse.duckdb dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .
clean:     ; rm -rf data warehouse/target warehouse/logs
