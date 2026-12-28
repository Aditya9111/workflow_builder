"""Test-only encrypt/decrypt callables for AGENT_OUTPUT_ENCRYPT_* env integration tests."""


def stub_encrypt(
    plaintext: str, *, workflow_id: str = "", run_id: str = "", node_id: str = ""
) -> str:
    return "x" + plaintext[::-1]


def stub_decrypt(
    ciphertext: str, *, workflow_id: str = "", run_id: str = "", node_id: str = ""
) -> str:
    if ciphertext.startswith("x"):
        return ciphertext[1:][::-1]
    return ciphertext
