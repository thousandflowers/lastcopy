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

The tests use fake data and no external network. [How it is built](README.md#how-it-is-built) says what each file does.

## Add a site

Write a class in `sites.py`, add it to `SITES`, and test it with a saved copy of the site's answer. The site must offer content that can be shared legally, and allow automatic reading.

## AI

This project is written with the help of AI, and you can use it too. Read and try what you send: you answer for it.
