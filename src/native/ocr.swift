// 그림 공고 읽기(맥 전용). 표준입력으로 그림을 받아 글자를 줄 단위로 출력한다.
import Foundation
import ImageIO
import Vision

let data = FileHandle.standardInput.readDataToEndOfFile()
guard let source = CGImageSourceCreateWithData(data as CFData, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(2) }

// 세로로 긴 공고 그림은 나눠 읽어야 작은 글씨가 뭉개지지 않는다
let tile = 1600, overlap = 80
var top = 0
while top < image.height {
    let height = min(tile, image.height - top)
    if let part = image.cropping(to: CGRect(x: 0, y: top, width: image.width, height: height)) {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["ko-KR", "en-US"]
        request.usesLanguageCorrection = true
        do { try VNImageRequestHandler(cgImage: part, options: [:]).perform([request]) } catch { exit(3) }
        for line in request.results ?? [] {
            if let best = line.topCandidates(1).first { print(best.string) }
        }
    }
    if top + height >= image.height { break }
    top += tile - overlap
}
