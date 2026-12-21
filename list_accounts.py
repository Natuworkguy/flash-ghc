"""Flash's dynamic account choices; only usernames, never auth tokens."""

import json

from gh_accounts import saved_accounts


def main():
    names, active = saved_accounts()
    choices = [{"value": "", "label": "Default (API key, environment or active CLI)"}]
    choices += [
        {"value": name, "label": "@" + name + (" (active in gh)" if name.casefold() == active.casefold() else "")}
        for name in names
    ]
    print(json.dumps(choices))


if __name__ == "__main__":
    main()
