const { Plugin, Style } = require("@opencode/plugin/gui")

const css = `
@media (min-width: 768px) {
  .md\\:max-w-session {
    max-width: none;
    margin-inline: 0;
  }
}
`

module.exports = Plugin.define({
  setup(ctx) {
    ctx.add(Style, css)
  },
})
