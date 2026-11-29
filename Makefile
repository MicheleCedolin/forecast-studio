PY ?= python3
export PYTHONPATH := src

.PHONY: test app data-check index hash template

test:            ## birim testleri (R ve torch gerektirmez)
	$(PY) -m pytest

app:             ## start the local interface (opens in the browser)
	$(PY) -m tsfstudio app

data-check:      ## compare data/tsf with the catalogue
	$(PY) -m tsfstudio data-check

index:           ## build the data summaries (_index.json)
	$(PY) -m tsfstudio index

hash:            ## veri parmak izi (SHA256SUMS.txt)
	$(PY) -m tsfstudio hash

template:        ## write the empty Excel template
	$(PY) -m tsfstudio template forecast_studio_template.xlsx
