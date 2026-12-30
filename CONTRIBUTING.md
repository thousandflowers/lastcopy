# Contributing

Problems, ideas and pull requests are welcome, in English or Italian.

## Report a problem

Use the issue form. It asks for the version, the hardware and the log. Never paste `secrets.conf` or your API key.

Especially useful: how it went on hardware other than a Raspberry Pi 3B, and corrections to the Chinese and Russian translations, which no native speaker has read yet.

## Change the code

- Python standard library only, and plain JavaScript. No dependencies to install.
- Every change in behaviour needs a test in `test_lastcopy.py`, and a line in `CHANGELOG.md`.
- Every sentence on the page or in an alert goes in `languages.json`, in all languages. A test fails if one is missing.
- Before opening a pull request:

```sh
python3 -m unittest -v
shellcheck -S warning *.sh docker/start.sh
```

The tests use fake data and no external network. [How it is built](docs/how-it-is-built.md) says what each file does.

## Suggest an archive, or become a curator

`curated.json` holds the archives chosen by hand, because they are hard to make or to get again. Every Lastcopy reads it once a day, without a new version.

- **One archive**: use the form "Suggest an archive". It asks for the link, the reason and the study it comes from, if there is one.
- **Curators**, for example researchers, open a pull request with several archives at once. A person checks each one before it goes in: that the data is open, and that the reason holds.

```json
"<info hash>": {"by": "Your name or group", "from": "academic/<collection>", "topics": ["health"], "paper": "10.1000/example", "why": ["One sentence in English."]}
```

`from` is a collection of Academic Torrents that contains it. The topics are the `id` values in `topics.json`. `paper` is the DOI and can be left out. Your name is shown next to the archive.

## Add a site

Write a class in `sites.py`, add it to `SITES`, and test it with a saved copy of the site's answer. The site must offer content that can be shared legally, and allow automatic reading.

## AI

This project is written with the help of AI, and you can use it too. Read and try what you send: you answer for it.
