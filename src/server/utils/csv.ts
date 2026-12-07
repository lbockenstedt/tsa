export function escapeCsvCell(value: unknown): string {
  if (value === null || value === undefined) {
    return '';
  }
  if (value instanceof Date) {
    return value.toISOString();
  }
  if (Array.isArray(value)) {
    return value.map((v) => String(v ?? '')).join('; ');
  }
  let strValue = String(value);
  if (/^[=+\-@]/.test(strValue) || strValue.includes('\t') || strValue.includes('\r')) {
    strValue = "'" + strValue;
  }
  if (strValue.includes(',') || strValue.includes('"') || strValue.includes('\n') || strValue.includes('\r')) {
    strValue = strValue.replace(/"/g, '""');
    strValue = '"' + strValue + '"';
  }
  return strValue;
}

export function toCsv(headers: string[], rows: unknown[][]): string {
  const headerRow = headers.map(escapeCsvCell).join(',');
  const dataRows = rows.map((row) => row.map(escapeCsvCell).join(',')).join('\r\n');
  return headerRow + '\r\n' + dataRows + '\r\n';
}
