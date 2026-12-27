.pragma library

function tipText(value) {
  return String(value || "").replace(/</g,"‹").replace(/>/g,"›").replace(/[\x00-\x09\x0b-\x1f\x7f]/g," ").slice(0,360)
}
