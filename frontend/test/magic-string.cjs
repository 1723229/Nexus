class MagicString {
  constructor(value) {
    this.original = String(value);
    this.value = this.original;
  }

  replaceAll(search, replacement) {
    this.value = this.value.split(search).join(replacement);
    return this;
  }

  hasChanged() {
    return this.value !== this.original;
  }

  generateMap() {
    return { toString: () => '' };
  }

  toString() {
    return this.value;
  }
}

module.exports = MagicString;
module.exports.default = MagicString;
