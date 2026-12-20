"""HTTP reads for the isolated verification stand. No credentials in the ML worker."""


class VerificationAPI:
    def __init__(self, client):
        self.client = client

    def get(self, path):
        return self.client.get(path).raise_for_status().json()

    def _read_cases(self, path, profile, params=None):
        grant = self.client.post("demo/session", json=profile).raise_for_status().json()
        headers = {"Authorization": "Bearer " + grant["access_token"]}
        try:
            return self.client.get(path, params=params, headers=headers).raise_for_status().json()
        finally:
            self.client.delete("demo/session", headers=headers).raise_for_status()

    def cases(self, *, review_id=None):
        params = {"limit": 500}
        if review_id is not None:
            params["review_id"] = review_id
        return self._read_cases("cases", {"role": "cx_analyst"}, params)

    def case(self, case_id, direction):
        return self._read_cases("cases/" + case_id, {"role": "head_of_direction", "direction": direction})
