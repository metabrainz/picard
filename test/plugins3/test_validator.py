# Picard, the next-generation MusicBrainz tagger
#
# Copyright (C) 2025 Philipp Wolfer
# Copyright (C) 2026 Laurent Monin
#
# This program is free software; you can redistribute it and/or
# modify it under the terms of the GNU General Public License
# as published by the Free Software Foundation; either version 2
# of the License, or (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with this program; if not, see <https://www.gnu.org/licenses/>.


from test.picardtestcase import (
    PicardTestCase,
    subtest_cases,
)

from picard.plugin3.validator import (
    DEFAULT_INTERFACES,
    INTERFACES,
    PLACEHOLDER_UUIDS,
    _is_placeholder_uuid,
    check_manifest_warnings,
    render_markdown,
    validate_manifest_dict,
    validate_signing_key,
    validate_signing_keys,
)


def _valid_manifest(**overrides):
    """Return a valid manifest dict, with optional field overrides."""
    manifest = {
        'uuid': '550e8400-e29b-41d4-a716-446655440000',
        'name': 'Test Plugin',
        'version': '1.0.0',
        'description': 'A test plugin',
        'api': ['3.0'],
        'authors': ['Test Author'],
        'license': 'GPL-2.0-or-later',
        'license_url': 'https://www.gnu.org/licenses/gpl-2.0.html',
    }
    manifest.update(overrides)
    return manifest


class TestManifestValidator(PicardTestCase):
    def test_validate_valid_manifest(self):
        """Test validation of a valid manifest."""
        manifest = _valid_manifest()
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

    def test_validate_missing_required_fields(self):
        """Test validation catches missing required fields."""
        manifest = {'name': 'Test Plugin'}
        errors = validate_manifest_dict(manifest)
        self.assertIn("Missing required field: uuid", errors)
        self.assertIn("Missing required field: description", errors)
        self.assertIn("Missing required field: api", errors)

    def test_validate_invalid_uuid(self):
        """Test validation catches invalid UUID."""
        manifest = _valid_manifest(uuid='not-a-uuid')
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("must be a valid UUID v4" in e for e in errors))

    def test_validate_invalid_field_types(self):
        """Test validation catches invalid field types."""
        manifest = _valid_manifest(name=123, api='3.0', authors='Test Author')
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'name' must be a string", errors)
        self.assertIn("Field 'authors' must be an array", errors)
        self.assertIn("Field 'api' must be an array", errors)

    def test_validate_string_length_constraints(self):
        """Test validation enforces string length constraints."""
        # Name too long
        manifest = _valid_manifest(name='x' * 101)
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("Field 'name' must be 1-100 characters" in e for e in errors))

        # Description too long
        manifest['name'] = 'Test Plugin'
        manifest['description'] = 'x' * 201  # Max is 200
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("Field 'description' must be 1-200 characters" in e for e in errors))

        # Long description too long
        manifest['description'] = 'A test plugin'
        manifest['long_description'] = 'x' * 2001  # Max is 2000
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("Field 'long_description' must be max 2000 characters" in e for e in errors))

    def test_validate_empty_strings(self):
        """Test validation catches empty strings as missing fields."""
        manifest = _valid_manifest(name='', description='')
        errors = validate_manifest_dict(manifest)
        # Empty strings are caught by "missing required field" check
        self.assertIn("Missing required field: name", errors)
        self.assertIn("Missing required field: description", errors)

    def test_validate_invalid_api_version(self):
        """Test validation catches invalid API version."""
        manifest = _valid_manifest(api=[''])
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("Invalid API version" in e for e in errors))

    def test_validate_empty_authors(self):
        """Test validation catches empty authors array."""
        manifest = _valid_manifest(authors=[])
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'authors' must contain at least one author if present", errors)

    def test_validate_invalid_category(self):
        """Test that unknown categories are accepted (forward compatibility)."""
        manifest = _valid_manifest(categories=['invalid_category'])
        errors = validate_manifest_dict(manifest)
        # Categories are not validated to allow forward/backward compatibility
        self.assertEqual(errors, [])

    def test_validate_categories(self):
        """Test validation of categories field."""
        # Valid categories
        manifest = _valid_manifest(categories=['metadata', 'coverart'])
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Empty categories
        manifest['categories'] = []
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'categories' must contain at least one category if present", errors)

        # Wrong type
        manifest['categories'] = 'metadata'
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'categories' must be an array", errors)

    def test_validate_empty_i18n_sections(self):
        """Test validation catches empty i18n sections."""
        manifest = _valid_manifest(name_i18n={}, description_i18n={})
        errors = validate_manifest_dict(manifest)
        self.assertIn("Section 'name_i18n' is present but empty", errors)
        self.assertIn("Section 'description_i18n' is present but empty", errors)

    def test_validate_valid_i18n_sections(self):
        """Test validation accepts valid i18n sections."""
        manifest = _valid_manifest(name_i18n={'de': 'Test Plugin'}, description_i18n={'de': 'Ein Test Plugin'})
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

    def test_validate_i18n_section_wrong_type(self):
        """Validation rejects an i18n section that is not a table/dict."""
        manifest = _valid_manifest(name_i18n='enabled')
        errors = validate_manifest_dict(manifest)
        self.assertIn("Section 'name_i18n' must be a table of locale -> string", errors)

    def test_validate_i18n_section_array(self):
        """Validation rejects an i18n section declared as an array."""
        manifest = _valid_manifest(name_i18n=['x'])
        errors = validate_manifest_dict(manifest)
        self.assertIn("Section 'name_i18n' must be a table of locale -> string", errors)

    def test_validate_i18n_non_string_value(self):
        """Validation rejects non-string values within an i18n section."""
        manifest = _valid_manifest(name_i18n={'en': 123})
        errors = validate_manifest_dict(manifest)
        self.assertIn("Section 'name_i18n' value for locale 'en' must be a string", errors)

    def test_validate_i18n_invalid_locale_key(self):
        """Validation rejects invalid locale keys within an i18n section."""
        manifest = _valid_manifest(name_i18n={'not-a-locale': 'X'})
        errors = validate_manifest_dict(manifest)
        self.assertIn("Section 'name_i18n' has invalid locale key 'not-a-locale'", errors)

    @subtest_cases(
        "locale",
        ['en', 'de', 'fr', 'pt', 'en_US', 'pt_BR', 'zh_CN', 'haw', 'haw_US'],
    )
    def test_validate_source_locale_valid(self, locale):
        manifest = _valid_manifest()
        manifest['source_locale'] = locale
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

    @subtest_cases(
        "locale",
        {
            'empty': ('',),
            'single letter': ('e',),
            'full word': ('english',),
            'hyphen separator': ('en-US',),
            'lowercase region': ('en_us',),
            'uppercase language': ('EN',),
            'three-letter region': ('en_USA',),
            'digits': ('123',),
            'trailing space': ('en ',),
            'one-letter region': ('en_U',),
        },
    )
    def test_validate_source_locale_invalid_format(self, locale):
        manifest = _valid_manifest()
        manifest['source_locale'] = locale
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('source_locale' in e for e in errors))

    def test_validate_source_locale_wrong_type(self):
        manifest = _valid_manifest()
        manifest['source_locale'] = 123
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'source_locale' must be a string", errors)

    def test_validate_license_field(self):
        """Test validation of license field."""
        manifest = _valid_manifest()

        # Valid license
        manifest['license'] = 'GPL-2.0-or-later'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Empty license
        manifest['license'] = ''
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'license' must not be empty", errors)

        # Wrong type
        manifest['license'] = 123
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'license' must be a string", errors)

    def test_validate_url_fields(self):
        """Test validation of URL fields (license_url, homepage)."""
        manifest = _valid_manifest()

        # Valid URLs
        manifest['license_url'] = 'https://www.gnu.org/licenses/gpl-2.0.html'
        manifest['homepage'] = 'https://github.com/user/plugin'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Empty license_url
        manifest['license_url'] = ''
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'license_url' must not be empty", errors)

        # Wrong type for homepage
        manifest['license_url'] = 'https://example.com'
        manifest['homepage'] = 123
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'homepage' must be a string", errors)

    def test_validate_report_bugs_to(self):
        """Test validation of report_bugs_to field (URL schemes only)."""
        manifest = _valid_manifest()

        # Valid https URL
        manifest['report_bugs_to'] = 'https://github.com/user/plugin/issues'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Valid http URL
        manifest['report_bugs_to'] = 'http://bugs.example.com'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Valid mailto URL
        manifest['report_bugs_to'] = 'mailto:bugs@example.com'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Invalid: bare email (must use mailto:)
        manifest['report_bugs_to'] = 'bugs@example.com'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("report_bugs_to" in e for e in errors))

        # Invalid: not a URL
        manifest['report_bugs_to'] = 'not-a-url'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any("report_bugs_to" in e for e in errors))

        # Empty string
        manifest['report_bugs_to'] = ''
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'report_bugs_to' must not be empty", errors)

        # Wrong type
        manifest['report_bugs_to'] = 123
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'report_bugs_to' must be a string", errors)

    def test_validate_min_python_version(self):
        """Test validation of min_python_version field."""
        manifest = _valid_manifest()

        # Valid version
        manifest['min_python_version'] = '3.9'
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Empty version
        manifest['min_python_version'] = ''
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'min_python_version' must not be empty", errors)

        # Wrong type
        manifest['min_python_version'] = 3.9
        errors = validate_manifest_dict(manifest)
        self.assertIn("Field 'min_python_version' must be a string", errors)

    def test_validate_markdown_in_long_description(self):
        """Test validation of markdown in long_description."""
        manifest = _valid_manifest()

        # Valid markdown
        manifest['long_description'] = '''
This is **bold** and *italic*.

- List item 1
- List item 2

`code example`
'''
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # HTML tags (not allowed)
        manifest['long_description'] = 'This has <b>HTML</b> tags'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('HTML tags' in e for e in errors))

        # Script tag (dangerous)
        manifest['long_description'] = 'This has <script>alert("xss")</script>'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('dangerous' in e for e in errors))

        # Excessive nesting (36+ spaces = 9+ nesting levels)
        manifest['long_description'] = ' ' * 40 + '- deeply nested item'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('excessive' in e for e in errors))

    def test_validate_markdown_in_long_description_i18n(self):
        """Test validation of markdown in long_description_i18n."""
        manifest = _valid_manifest(long_description='Valid **markdown**')

        # Valid markdown in i18n
        manifest['long_description_i18n'] = {'de': 'Gültig **markdown**', 'fr': 'Valide **markdown**'}
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # HTML in i18n (should fail)
        manifest['long_description_i18n']['de'] = 'HTML <b>tags</b>'
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('long_description_i18n.de' in e and 'HTML' in e for e in errors))

    def test_validate_markdown_parsing(self):
        """Test that markdown module is used to validate syntax."""
        # Skip test if markdown module is not available
        if render_markdown is None:
            self.skipTest("Markdown module not available")

        manifest = _valid_manifest()

        # Valid markdown with code blocks
        manifest['long_description'] = '''
Example code:

```python
def hello():
    print("world")
```

And a list:
- Item 1
- Item 2
'''
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])

        # Test that complex markdown is actually parsed
        manifest['long_description'] = '''
# Heading

**Bold** and *italic* text.

- List item 1
- List item 2

```python
code block
```

[Link](https://example.com)
'''
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [], "Valid complex markdown should not produce errors")

    @subtest_cases("uuid", PLACEHOLDER_UUIDS)
    def test_validate_placeholder_uuids(self, uuid):
        """Test validation catches various placeholder/test UUIDs."""
        manifest = _valid_manifest(uuid=uuid)
        errors = validate_manifest_dict(manifest)
        self.assertTrue(any('placeholder/test UUID' in e for e in errors))

    @subtest_cases("uuid", PLACEHOLDER_UUIDS)
    def test_validate_all_known_placeholders_fail_entropy(self, uuid):
        """Test that all UUIDs in PLACEHOLDER_UUIDS fail Shannon entropy check."""
        self.assertTrue(_is_placeholder_uuid(uuid), f"UUID {uuid} should be detected as placeholder")

    @subtest_cases(
        "uuid",
        [
            '74807b76-c451-419f-bbd4-42a78e2444a6',  # ReplayGain plugin
            '550e8400-e29b-41d4-a716-446655440000',
            'f47ac10b-58cc-4372-a567-0e02b2c3d479',
            '3d6f0e4a-8c9b-4f2e-a1d7-5b8c9e0f1a2b',
        ],
    )
    def test_validate_real_uuids(self, uuid):
        """Test that real UUIDs are not flagged as placeholders."""
        manifest = _valid_manifest(uuid=uuid)
        errors = validate_manifest_dict(manifest)
        self.assertEqual(errors, [])


class TestManifestInterfaces(PicardTestCase):
    def test_interfaces_constants(self):
        self.assertEqual(INTERFACES, ['qt-gui', 'headless'])
        self.assertEqual(DEFAULT_INTERFACES, ['qt-gui'])

    @subtest_cases(
        "interfaces",
        {
            'gui only': (['qt-gui'],),
            'headless only': (['headless'],),
            'both': (['qt-gui', 'headless'],),
            'unknown identifier': (['qt-gui', 'web'],),
        },
    )
    def test_validate_interfaces_valid(self, interfaces):
        manifest = _valid_manifest(interfaces=interfaces)
        self.assertEqual(validate_manifest_dict(manifest), [])

    def test_validate_interfaces_absent_is_valid(self):
        self.assertNotIn('interfaces', _valid_manifest())
        self.assertEqual(validate_manifest_dict(_valid_manifest()), [])

    def test_validate_interfaces_empty(self):
        errors = validate_manifest_dict(_valid_manifest(interfaces=[]))
        self.assertIn("Field 'interfaces' must contain at least one interface if present", errors)

    def test_validate_interfaces_not_an_array(self):
        errors = validate_manifest_dict(_valid_manifest(interfaces='qt-gui'))
        self.assertIn("Field 'interfaces' must be an array", errors)

    @subtest_cases(
        "item",
        {
            'integer': (1,),
            'empty string': ('',),
            'blank string': ('  ',),
            'table': ({'name': 'qt-gui'},),
        },
    )
    def test_validate_interfaces_invalid_item(self, item):
        errors = validate_manifest_dict(_valid_manifest(interfaces=['qt-gui', item]))
        self.assertIn(f"Invalid interface: {item}", errors)


class TestManifestWarnings(PicardTestCase):
    def test_no_warning_when_declared(self):
        manifest = _valid_manifest(interfaces=['qt-gui', 'headless'])
        self.assertEqual(check_manifest_warnings(manifest), [])

    def test_warning_when_missing(self):
        warnings = check_manifest_warnings(_valid_manifest())
        self.assertEqual(len(warnings), 1)
        self.assertIn("'interfaces'", warnings[0])
        self.assertIn('qt-gui', warnings[0])

    def test_warning_unknown_interface(self):
        warnings = check_manifest_warnings(_valid_manifest(interfaces=['qt-gui', 'web']))
        self.assertEqual(len(warnings), 1)
        self.assertIn("Unknown interface 'web'", warnings[0])

    def test_warning_duplicate_interface(self):
        warnings = check_manifest_warnings(_valid_manifest(interfaces=['qt-gui', 'qt-gui']))
        self.assertEqual(len(warnings), 1)
        self.assertIn("Duplicate interface 'qt-gui'", warnings[0])

    @subtest_cases(
        "interfaces",
        {
            'not an array': ('qt-gui',),
            'empty': ([],),
            'non-string items': ([1, None],),
        },
    )
    def test_no_warning_for_malformed_interfaces(self, interfaces):
        """Malformed values are reported as errors by the validator, not as warnings."""
        self.assertEqual(check_manifest_warnings(_valid_manifest(interfaces=interfaces)), [])

    @subtest_cases(
        "interfaces,api",
        {
            'headless only, API 3.0': (['headless'], ['3.0']),
            'headless only, API 3.0 and 3.1': (['headless'], ['3.0', '3.1']),
            'unknown interface only, API 3.0': (['web'], ['3.0']),
        },
    )
    def test_warning_plugin_without_gui_loadable_by_older_picard(self, interfaces, api):
        """A Picard supporting only API 3.0 ignores the interfaces: it would load the plugin in its GUI."""
        warnings = check_manifest_warnings(_valid_manifest(interfaces=interfaces, api=api))
        api_warnings = [w for w in warnings if 'API' in w]
        self.assertEqual(len(api_warnings), 1, warnings)
        self.assertIn('3.1', api_warnings[0])
        self.assertIn("'3.0'", api_warnings[0])

    @subtest_cases(
        "interfaces,api",
        {
            'headless only, API 3.1': (['headless'], ['3.1']),
            'headless only, newer API': (['headless'], ['3.1', '4.0']),
            'GUI and headless, API 3.0': (['qt-gui', 'headless'], ['3.0']),
            'GUI only, API 3.0': (['qt-gui'], ['3.0']),
            'malformed API version': (['headless'], ['x', '3.1']),
            'API not an array': (['headless'], '3.0'),
        },
    )
    def test_no_api_warning(self, interfaces, api):
        warnings = check_manifest_warnings(_valid_manifest(interfaces=interfaces, api=api))
        self.assertEqual([w for w in warnings if 'API' in w], [])


class TestSigningKeyValidator(PicardTestCase):
    @subtest_cases(
        "key",
        {
            'ssh ed25519': ('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghijklmnop',),
            'ssh ed25519 with comment': ('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghij maintainer@example',),
            'ssh rsa': ('ssh-rsa AAAAB3NzaC1yc2EAAAADAQABAAABgQDexample',),
            'ssh ecdsa': ('ecdsa-sha2-nistp256 AAAAE2VjZHNhLXNoYTItbmlzdHAyNTYAAAAIbmlzdHAyNTY',),
            'ssh sk-ed25519': ('sk-ssh-ed25519@openssh.com AAAAGnNrLXNzaC1lZDI1NTE5QG9wZW5zc2guY29t',),
            'unusual/future ssh type accepted': ('ssh-future-type AAAAB3NzaC1yc2EAAAADAQABAAABgQDexample',),
            'openpgp 40 hex': ('openpgp:4AC0A7FE37970823F5F4ABDDD859F01B646C07A7',),
            'openpgp 64 hex': ('openpgp:' + 'a' * 64,),
            'openpgp uppercase prefix tolerated': ('OpenPGP:4AC0A7FE37970823F5F4ABDDD859F01B646C07A7',),
            'leading/trailing whitespace': ('  ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghij  ',),
        },
    )
    def test_valid_signing_key(self, key):
        self.assertIsNone(validate_signing_key(key))

    @subtest_cases(
        "key",
        {
            'empty': ('',),
            'whitespace only': ('   ',),
            'ssh missing body': ('ssh-ed25519',),
            'ssh non-base64 body': ('ssh-ed25519 not valid base64!',),
            'ssh body too short': ('ssh-ed25519 AAAA',),
            'openpgp short fingerprint': ('openpgp:DEADBEEF',),
            'openpgp non-hex fingerprint': ('openpgp:' + 'z' * 40,),
            'bare fingerprint without prefix': ('4AC0A7FE37970823F5F4ABDDD859F01B646C07A7',),
            'random single token': ('just-some-text',),
            'newline in comment': ('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghij c\n* cert-authority x',),
            'carriage return in comment': ('ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghij c\rx',),
        },
    )
    def test_invalid_signing_key(self, key):
        self.assertIsNotNone(validate_signing_key(key))

    def test_non_string_signing_key(self):
        self.assertIsNotNone(validate_signing_key(123))

    def test_validate_signing_keys_empty_or_absent(self):
        self.assertEqual(validate_signing_keys(None), [])
        self.assertEqual(validate_signing_keys([]), [])

    def test_validate_signing_keys_not_a_list(self):
        errors = validate_signing_keys('ssh-ed25519 AAAA')
        self.assertIn("Field 'signing_keys' must be an array", errors)

    def test_validate_signing_keys_all_valid(self):
        keys = [
            'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIabcDEFghij',
            'openpgp:4AC0A7FE37970823F5F4ABDDD859F01B646C07A7',
        ]
        self.assertEqual(validate_signing_keys(keys), [])

    def test_validate_signing_keys_collects_each_error(self):
        keys = ['bad', 'openpgp:DEADBEEF']
        errors = validate_signing_keys(keys)
        self.assertEqual(len(errors), 2)
