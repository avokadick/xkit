# Security and privacy

Use xkit only in a trusted local process with accounts and applications you are authorized to manage.

- A session cookie grants account access. Keep it out of source control, shell arguments, screenshots, issue reports and chat. Revoke exposed sessions in X. Remove unneeded third-party grants separately.
- Python results, exception text, account dictionaries, proxy URLs, SQLite databases and third-party logs may contain credentials. Never serialize them directly into logs or HTTP responses. The CLI filters its own output. Dependency logs require separate review.
- Keep a separate private database per account set. A persistent twscrape pool can reuse existing credentials. Use the temporary default when isolation matters.
- OAuth may grant permissions immediately. Check the trusted app, callback destination and scopes yourself. Extra headers apply only to the initial app origin. Cookies use normal domain rules. Callbacks and redirects require HTTPS on port 443.
- Never expose the OAuth URL argument as an unrestricted web endpoint. The client can navigate third-party hosts and does not enforce a network egress policy. Restrict destinations outside the library.
- Report security issues privately to the maintainer. Use GitHub private vulnerability reporting if enabled. Do not post a credential or a working exploit in a public issue.
