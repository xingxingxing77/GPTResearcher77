# GPT Researcher

The gpt-researcher npm package is a WebSocket client for interacting with GPT Researcher.

<div align="center" id="top">


####

[![Website](https://img.shields.io/badge/Official%20Website-example.com-teal?style=for-the-badge&logo=world&logoColor=white&color=0891b2)](https://example.com)
[![Documentation](https://img.shields.io/badge/Documentation-DOCS-f472b6?logo=googledocs&logoColor=white&style=for-the-badge)](https://docs.example.com)
[![Discord Follow](https://img.shields.io/badge/discord-disabled-grey?style=for-the-badge&theme=clean-inverted&?compact=true)](https://github.com/xingxingxing77/GPTResearcher77/issues)

[![PyPI version](https://img.shields.io/pypi/v/gpt-researcher?logo=pypi&logoColor=white&style=flat)](https://badge.fury.io/py/gpt-researcher)
![GitHub Release](https://img.shields.io/github/v/release/xingxingxing77/GPTResearcher77?style=flat&logo=github)
[![Open In Colab](https://img.shields.io/static/v1?message=Open%20in%20Colab&logo=googlecolab&labelColor=grey&color=yellow&label=%20&style=flat&logoSize=40)](https://colab.research.google.com/github/xingxingxing77/GPTResearcher77/blob/master/docs/docs/examples/pip-run.ipynb)
[![Docker Image Version](https://img.shields.io/docker/v/elestio/gpt-researcher/latest?arch=amd64&style=flat&logo=docker&logoColor=white&color=1D63ED)](https://hub.docker.com/r/gptresearcher/gpt-researcher)

[English](README.md) | [中文](README-zh_CN.md) | [日本語](README-ja_JP.md) | [한국어](README-ko_KR.md)

</div>

# 🔎 GPT Researcher

**GPT Researcher is an open deep research agent designed for both web and local research on any given task.** 

The agent produces detailed, factual, and unbiased research reports with citations. GPT Researcher provides a full suite of customization options to create tailor made and domain specific research agents. Inspired by the recent [Plan-and-Solve](https://arxiv.org/abs/2305.04091) and [RAG](https://arxiv.org/abs/2005.11401) papers, GPT Researcher addresses misinformation, speed, determinism, and reliability by offering stable performance and increased speed through parallelized agent work.

**Our mission is to empower individuals and organizations with accurate, unbiased, and factual information through AI.**

## Installation

```bash
npm install gpt-researcher
```

## Usage

### Basic Usage

```javascript
const GPTResearcher = require('gpt-researcher');

const researcher = new GPTResearcher({
  host: 'http://localhost:8000',
  logListener: (data) => console.log('logListener logging data: ',data)
});

researcher.sendMessage({
  query: 'Does providing better context reduce LLM hallucinations?'
});
```


### Log Data Structure

The `logListener` function receives log data with this structure:

```javascript
{
  type: 'logs',
  content: string,    // e.g., 'added_source_url', 'researching', 'scraping_content'
  output: string,     // Human-readable output message
  metadata: any       // Additional data (URLs, counts, etc.)
}
```

Common log content types:

```javascript
'added_source_url': New source URL added
'researching': Research status updates
'scraping_urls': Starting URL scraping
'scraping_content': Content scraping progress
'scraping_images': Image processing updates
'scraping_complete': Scraping completion
'fetching_query_content': Query processing
```

### Parameters

- `task` (required): The research question or task to investigate
- `reportType` (optional): Type of report to generate (default: 'research_report')
- `reportSource` (optional): Source of the report data (default: 'web')
- `tone` (optional): Tone of the report
- `queryDomains` (optional): Array of domain names to filter search results


### Advanced usage

```javascript
const researcher = new GPTResearcher({
  host: 'http://localhost:8000',
  logListener: (data) => console.log('Log:', data)
});

// Advanced usage with all parameters
researcher.sendMessage({
  task: "What are the latest developments in AI?",
  reportType: "research_report",
  reportSource: "web",
  queryDomains: ["techcrunch.com", "wired.com"]
});