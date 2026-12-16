import Foundation
import CoreImage
import AppKit
let filter = CIFilter(name:"CIQRCodeGenerator")!
filter.setValue(FileHandle.standardInput.readDataToEndOfFile(),forKey:"inputMessage")
let img = filter.outputImage!.transformed(by:CGAffineTransform(scaleX:9,y:9))
let area = img.extent.insetBy(dx:-45,dy:-45)
let white = CIImage(color:CIColor.white).cropped(to:area)
let cg = CIContext().createCGImage(img.composited(over:white),from:area)!
FileHandle.standardOutput.write(NSBitmapImageRep(cgImage:cg).representation(using:.png,properties:[:])!)
