"""Printix wording and flags for the generated tools (hooks read by generated.py)."""
PAGING_PARAMS = (("page_size", "page"),)
UNTESTED = True
EMPTY_WRITE_UNKNOWN = True
# Withheld from every tool's answer: passwords, PINs, card secrets, SNMP communities and keys, sign-in codes, tokens, signed links.
DROP_PATTERN = (r"pass(?:word|wd)|secret|token|^pin$|community|authentication_?key|privacy_?key|id_?code|card_?number|"
                r"upload_?links?|signed|signature|sas_?")
SECRET_TOOLS = {
    "printix_generate_id_code": "Returns the user's new 6-digit sign-in ID code, which replaces the previous one.",
    "printix_submit_job": "Returns the signed upload link(s) and headers for the job; the link is a time-limited credential for the document storage.",
}
OVERWRITES = ("printix_update_site", "printix_update_network", "printix_update_snmp_configuration")
EFFECTS = {
    "printix_submit_job": "Creates a print job in the queue and returns where to upload the document (use printix_upload_job_file, then printix_complete_upload). "
        "With release_immediately=true (the default) it prints once the upload is completed. An unfinished job can be removed with printix_delete_job.",
    "printix_complete_upload": "Tells Printix the document upload of the job is finished; the job is then released or held as submitted and may print. Not undoable once printed; a queued job can be deleted.",
    "printix_delete_job": "Deletes one print job permanently. It cannot be restored.",
    "printix_change_job_owner": "Changes which user owns the print job; the previous owner can be set again the same way.",
    "printix_create_user": "Creates a guest user (role GUEST_USER) or a user (role USER, user manager applications only). Undo for a guest: printix_delete_user. May send a welcome email.",
    "printix_delete_user": "Deletes one guest user permanently, with their cards and jobs. It cannot be restored.",
    "printix_generate_id_code": "Replaces the user's current ID code with a new one; the old code stops working immediately and cannot be recovered.",
    "printix_create_group": "Creates a user group. Undo: printix_delete_group.",
    "printix_delete_group": "Deletes one group. It cannot be restored; members are not deleted.",
    "printix_register_card": "Registers a card (base64 card number in 'secret') to the user, so the card can release that user's jobs. Undo: printix_delete_card.",
    "printix_delete_card": "Deletes one registered card permanently; it can be registered again.",
    "printix_create_site": "Creates a site. Undo: printix_delete_site.",
    "printix_update_site": "Replaces the site's settings with the body sent (PUT): fields left out may be reset, so send the whole record. The old values are not kept.",
    "printix_delete_site": "Deletes one site permanently. It cannot be restored.",
    "printix_create_network": "Creates a network. Undo: printix_delete_network.",
    "printix_update_network": "Replaces the network's settings with the body sent (PUT): fields left out may be reset, so send the whole record. The old values are not kept.",
    "printix_delete_network": "Deletes one network permanently. It cannot be restored.",
    "printix_create_snmp_configuration": "Creates an SNMP configuration (the community names or keys in the body are secrets and are never returned). Undo: printix_delete_snmp_configuration.",
    "printix_update_snmp_configuration": "Replaces the SNMP configuration with the body sent (PUT), including its community names and keys; the old values are not kept and cannot be read back.",
    "printix_delete_snmp_configuration": "Deletes one SNMP configuration permanently. It cannot be restored.",
}
